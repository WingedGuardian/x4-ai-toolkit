#!/usr/bin/env python
"""Corpus-wide hunt for the false-OK class: ops reported applied that change nothing.

Generalises the defect found 2026-08-08 (a `<replace>` on the document root was
discarded by a bare `continue` while apply_diff reported applied=True). Instead
of trusting that one instance was the only one, apply EVERY op of EVERY installed
mod against its real base document and compare what the tool SAYS against what
the tree DOES.

Two directions, both real defects:
  * FALSE OK    — ok=True but the tree is byte-identical after the op
  * FALSE ALARM — ok=False but the tree changed anyway

An attribute <replace> that sets a value it already had is genuinely idempotent,
so those are excluded; only STRUCTURAL ops (element payloads, removes) are held
to "must change something".

Run:  uv run python gates/noop_audit.py [--limit=N] [--verbose]
Exit: 0 clean, 1 any false OK / false alarm, 2 could not look -- any mod XML or
      catalog was UNREADABLE (its ops were never audited), or no op applied to its
      base. Findings outrank the refusal: a real false OK is rc 1 even beside an
      unreadable catalog. (AUDIT-2026-09-24 GT-1: the UNREADABLE list used to be
      collected and never read, so an unreadable catalog audited as clean, rc 0.)
"""
from __future__ import annotations

import copy
import glob
import os
import sys
from collections import Counter
from pathlib import Path

from lxml import etree

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _env  # noqa: E402
from x4validate import _cat, _merge  # noqa: E402

REF = _env.reference()
EXT = _env.extensions()
VERBOSE = "--verbose" in sys.argv
LIMIT = next((int(a.split("=")[1]) for a in sys.argv if a.startswith("--limit=")), 0)


def vanilla_index() -> dict[str, str]:
    out = {}
    for p in glob.iglob(str(REF / "**" / "*.xml"), recursive=True):
        out[os.path.relpath(p, REF).replace("\\", "/").lower()] = p
    return out


UNREADABLE: list[str] = []


def mod_docs(mod: Path):
    """(vpath, bytes) for every XML the mod ships, packed or loose.

    Packed first, then the loose `iglob` below — the reverse of `_scan`'s order,
    and without `_scan`'s `yielded` shadowing set, so a vpath shipped BOTH ways is
    yielded twice and the packed copy is audited even though the engine ignores it
    (loose shadows packed). MEASURED 2026-08-13 over 123 installed mods: exactly
    **1 mod, 1 file** does that (`rook`, `t/0001.xml`), so the divergence is real
    and negligible. Recorded rather than fixed; revisit if that count grows.
    """
    try:
        for vp, mem in _cat.mod_vfs(mod, packed_only=True).items():  # packed-ok: loose iglob below
            try:
                yield vp, _cat.read_member(mem, verify=False)
            except Exception as exc:                    # a reader failure is itself a finding
                UNREADABLE.append(f"{mod.name}/{vp}: {exc!r}")
    except Exception as exc:
        # NOT `pass`: an unreadable archive means NONE of this mod's ops were
        # audited. Swallowing that turns "I could not check this mod" into
        # "this mod is clean" — the exact failure this gate exists to catch.
        UNREADABLE.append(f"{mod.name}: catalog unreadable ({exc!r})")
    for p in glob.iglob(str(mod / "**" / "*.xml"), recursive=True):
        try:
            yield os.path.relpath(p, mod).replace("\\", "/"), open(p, "rb").read()
        except Exception as exc:
            UNREADABLE.append(f"{mod.name}/{p}: {exc!r}")


def cross_mod_base(vpath: str, mods_by_name: dict) -> etree._Element | None:
    """Resolve `extensions/<owner>/<rel>` against the OWNER mod's own copy.

    A cross-mod patch targets a file another mod ships, so there is no vanilla
    document to apply it to — but there IS a real base, and without it a third
    of the corpus's cross-mod ops go unaudited.
    """
    parts = vpath.split("/")
    if len(parts) < 3 or parts[0].lower() != "extensions":
        return None
    owner = mods_by_name.get(parts[1].lower())
    if owner is None:
        return None
    rel = "/".join(parts[2:])
    data = None
    loose = owner / rel
    if loose.is_file():
        try:
            data = loose.read_bytes()
        except OSError:
            return None  # silent-ok: counted by the caller as "no base doc anywhere"
    else:
        try:
            data = _cat.read_path(owner, rel, verify=False)
        except Exception:
            return None  # silent-ok: counted as "no base doc anywhere"
    if not data:
        return None
    try:
        root = etree.fromstring(data)
    except Exception:
        return None  # silent-ok: owner file unparseable; counted as "no base doc anywhere"
    # The owner's own file must be a real document, not itself a diff.
    return root if root.tag != "diff" else None


def is_structural(op: etree._Element) -> bool:
    """Ops that MUST alter the tree when applied."""
    kids = [c for c in op if isinstance(c.tag, str)]
    if op.tag == "remove":
        return True
    if op.tag in ("replace", "add"):
        return bool(kids)
    return False


def _canon(e: etree._Element):
    """Content identity of an element: tag, attributes, stripped text, element children.
    Whitespace-only text and tails are formatting, not content."""
    return (e.tag, tuple(sorted(e.attrib.items())), (e.text or "").strip(),
            tuple(_canon(c) for c in e if isinstance(c.tag, str)))


def is_idempotent_replace(op: etree._Element, base: etree._Element) -> bool:
    """True when a <replace> with ONE element payload targets only nodes whose content
    already EQUALS that payload -- applied, and correctly changes nothing.

    MEASURED 2026-09-28 (v3.3.0 release gate run): 6 of noop_audit's 8 "FALSE OK" rows were
    the Boron/Terran DLC replacing `<loadout/>` with an identical `<loadout/>`. Anything this
    cannot decide (not a replace, several payload children, a selector lxml cannot evaluate,
    no target) is NOT excused: the row stays a FALSE OK."""
    if op.tag != "replace":
        return False
    kids = [c for c in op if isinstance(c.tag, str)]
    if len(kids) != 1:
        return False
    try:
        targets = base.xpath(op.get("sel") or "")
    except etree.XPathError:  # silent-ok: not excused -> the row STAYS a reported FALSE OK
        return False
    targets = [t for t in targets if isinstance(t, etree._Element)] if isinstance(targets, list) else []
    return bool(targets) and all(_canon(t) == _canon(kids[0]) for t in targets)


def main() -> int:
    van = vanilla_index()
    false_ok, false_alarm, unparseable = [], [], []
    # Preset, so a zero is printed. An op that did not apply tests only the FALSE ALARM side.
    stats = Counter({"ops checked": 0, "ops applied": 0, "ops not applied": 0})
    mods = [d for d in sorted(EXT.iterdir()) if d.is_dir()]
    mods_by_name = {d.name.lower(): d for d in mods}
    if LIMIT:
        mods = mods[:LIMIT]

    for mod in mods:
        for vp, data in mod_docs(mod):
            if b"<diff" not in data:
                continue
            try:
                droot = etree.fromstring(data)
            except Exception as exc:
                stats["unparseable diff"] += 1
                unparseable.append((mod.name, vp, str(exc).split("\n")[0]))
                continue
            if droot.tag != "diff":
                continue
            key = vp.lower()
            base_path = van.get(key)
            base = None
            if base_path is None and key.startswith("extensions/"):
                parts = vp.split("/")
                if len(parts) > 2 and not parts[1].lower().startswith("ego_dlc_"):
                    base_path = van.get("/".join(parts[2:]).lower())
            if base_path is None:
                # CROSS-MOD: the target is another MOD's file, not a vanilla one.
                # Skipping these left 433 ops unaudited — a third of the corpus's
                # cross-mod surface, and exactly where a patch is most fragile.
                base = cross_mod_base(vp, mods_by_name)
                if base is None:
                    stats["no base doc anywhere"] += 1
                    continue
                stats["cross-mod base resolved"] += 1
            if base is None:
                try:
                    base = etree.parse(base_path).getroot()
                except Exception:
                    stats["unparseable base"] += 1
                    continue

            for op in droot:
                if not isinstance(op.tag, str) or op.tag not in ("add", "replace", "remove"):
                    continue
                tree = copy.deepcopy(base)
                before = etree.tostring(tree)
                try:
                    applied = _merge.apply_diff(tree, _wrap(op))
                except Exception as exc:
                    false_ok.append((mod.name, vp, op.get("sel"), f"CRASH {exc!r}"))
                    continue
                if not applied:
                    continue
                rec = applied[0]
                changed = etree.tostring(tree) != before
                stats["ops checked"] += 1
                if getattr(rec, "skipped_if", False):
                    stats["if= guard skipped (by design)"] += 1
                    continue
                stats["ops applied" if rec.ok else "ops not applied"] += 1
                if rec.ok and not changed and is_structural(op):
                    if is_idempotent_replace(op, base):
                        stats["replace with an identical payload (by design)"] += 1
                    else:
                        false_ok.append((mod.name, vp, op.get("sel"), rec.detail))
                elif not rec.ok and changed:
                    false_alarm.append((mod.name, vp, op.get("sel"), rec.detail))

    print("=" * 92)
    print("NO-OP AUDIT — does what the tool REPORTS match what the tree DOES?")
    print("=" * 92)
    for k, v in stats.most_common():
        print(f"  {k:<28}{v}")
    print(f"\n  FALSE OK    (said applied, changed nothing): {len(false_ok)}")
    print(f"  FALSE ALARM (said not applied, changed it):  {len(false_alarm)}")

    for label, rows in (("FALSE OK", false_ok), ("FALSE ALARM", false_alarm)):
        for mod, vp, sel, detail in rows[:40]:
            print(f"\n  {label}  {mod}")
            print(f"     {vp}")
            print(f"     sel={sel!r}  detail={detail!r}")
        if len(rows) > 40:
            print(f"  ... and {len(rows) - 40} more")

    if unparseable:
        print(f"\n  UNPARSEABLE mod XML ({len(unparseable)}) — upstream defects:")
        for mod, vp, why in unparseable:
            print(f"     {mod:<28} {vp}")
            print(f"        {why}")

    if UNREADABLE:
        print(f"\n  UNREADABLE ({len(UNREADABLE)}) -- NONE of these were audited:")
        for line in UNREADABLE:
            print(f"     {line}")

    if false_ok or false_alarm:
        return 1
    if UNREADABLE:
        print(f"\nNOT A CLEAN AUDIT: {len(UNREADABLE)} catalog(s)/file(s) could not be read, "
              "so their ops were never compared. rc 2 (could not look), not 0.",
              file=sys.stderr)
        return 2
    if not stats["ops applied"]:
        return _env.nothing_checked("noop_audit", "no diff op applied to its base document")
    return 0


def _wrap(op: etree._Element) -> etree._Element:
    d = etree.Element("diff")
    d.append(copy.deepcopy(op))
    return d


if __name__ == "__main__":
    raise SystemExit(main())
