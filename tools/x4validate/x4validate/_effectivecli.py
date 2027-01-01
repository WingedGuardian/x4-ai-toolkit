"""x4effective CLI: argument parsing and rendering for :mod:`x4validate._effective`.

Split out of `_effective.py` for F69. `_effective.py` is an `ENGINE_SOURCE`, so
the freshness fingerprint hashes its BYTES. That meant editing an error message
invalidated the effective store AND BaseX `x4eff` exactly as a merge-semantics
change would, while the stale banner asserted *"the SAME inputs would now merge
differently"*. MEASURED 2026-08-27: two edits in one session moved the hash, the
second a pure DOCSTRING (10 lines added, 0 executable).

The population is what was wrong, not the hash. Making the hash cleverer -- an
AST or token-level digest -- would move it to the UNSAFE side, where one missed
merge change reintroduces the 2026-08-13 defect that recorded vanilla engine
values as VRO's (140 of 194 rows, 72%). Nothing here can change a merged value.
"""

from __future__ import annotations

import json as _json
import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

from lxml import etree

from x4validate import __version__, _closedpipe, _effective, _inputs, _merge, _paths, _registry
from x4validate._provenance import Recorder, annotate_tree, comment_safe
from x4validate._effective import (
    BUILDABLE_KINDS,
    LIBRARY_REGISTRIES,
    _ADVISORY,
    _connect,
    _count_line,
    active_mods,
    build,
    build_touch_map,
    effective_db,
    ordered_overlays,
    store_freshness,
    touchers_for,
)


def _base_defines_entity(cfg, kind: str, vpath: str, name: str) -> bool:
    """Does the base+DLC tree at *vpath* (no mods) define the entity *kind*/*name*?

    Registry kinds are matched on their key attribute (`LIBRARY_REGISTRIES`), macros
    and components on `@name`. A kind this does not know is answered by file
    existence alone -- the pre-AN-4 behaviour -- because guessing its identity rule
    would be a second, unreviewed definition of the store's key.
    """
    tree = _merge.build_effective(vpath, _merge.replace(cfg, overlays=())).tree
    if tree is None:
        return False
    if kind in LIBRARY_REGISTRIES:
        _vp, child, _klass, key = LIBRARY_REGISTRIES[kind]
        return any(el.get(key) == name for el in tree.findall(child))
    if kind in ("macro", "component"):
        els = [tree] if tree.tag == kind else tree.iter(kind)
        return any(el.get("name") == name for el in els)
    return True


def _winner_not_origin_note(vpath: str, chain_json: str | None, cfg=None,
                            kind: str | None = None,
                            name: str | None = None) -> str | None:
    """Disclaimer for a chain that shows a WINNER and reads like an ORIGIN (F64).

    A root ``<replace sel="//macros">`` swaps the whole document, so base
    contributes NO chain entry -- and that is VRO's dominant idiom (848
    root-replaces, CLAUDE.md #10). A single-entry chain therefore reads as
    "this mod introduced this" when it usually means "this mod re-supplied what
    vanilla already had".

    PEER-MEASURED: of 35,423 single-op root-replace attributes, 23,182 (65.4%)
    also exist in vanilla with the chain hiding it; only 39 vpaths are genuinely
    mod-added. `bullet_arg_m_ion_01_mk1_macro` is the sharpest case -- vanilla 10,
    live 10, chain ``[vro]``: identical value, sole credit, no hint a base file
    exists. It cost a real design conclusion ("VRO added Kha'ak shield
    disruption" -- false).

    SCOPE IS EXISTENCE, NOT THE VANILLA VALUE, on purpose. Reporting the value
    would mean re-deriving the property flatten, and a second implementation of a
    normaliser is exactly what made an independent check of this very defect
    report 2.6% where the answer was 65.4%. `base_has` answers existence, handles
    the DLC-prefix trap, and is not a second door.

    Returns None -- deliberately silent -- when there is nothing to disclaim:
    a pure-base value, a chain that already names base, or a vpath base+DLC do
    not ship (those 39 are genuinely mod-added and must not be slandered as
    re-supplies). A note that fires on the common case trains you to ignore it.
    """
    if not vpath or not chain_json:
        return None
    try:
        chain = json.loads(chain_json)
    except (ValueError, TypeError):  # silent-ok: a malformed chain is a STORE defect,
        # surfaced by the build and by claims_audit; this is an advisory annotation and
        # must not invent a second error channel for it.
        return None
    if len(chain) != 1 or not chain[0] or chain[0][0] == "base":
        return None
    try:
        cfg = cfg if cfg is not None else _merge.Config()
        if not _effective.base_has(cfg, vpath):
            return None
        # THE FILE IS NOT THE ENTITY (AUDIT-2026-09-24 AN-4). Base shipping
        # libraries/wares.xml says nothing about a ware a mod ADDED to it, and the
        # note then told the user a genuinely introduced ware had merely "won".
        # Given the entity, ask whether base+DLC actually DEFINE it.
        if kind and name and not _base_defines_entity(cfg, kind, vpath, name):
            return None
    except Exception:  # silent-ok: no resolvable reference tree means the question
        # 'does base ship this?' is UNANSWERABLE here, and an absent advisory note is a
        # non-answer while a wrong one would be a false claim. The caller's real output
        # (the chain itself) is unaffected, so there is no work silently not done.
        return None
    return (f"    (base+DLC ALSO supply {vpath} -- this chain shows which source "
            f"WON, not which introduced the value)")


#: The TSV cell escaping, PostgreSQL COPY text format: lossless, and reversible by one regex.
TSV_ESCAPING = ("cells are TAB-separated, one row per line; inside a cell a backslash prints as \\\\, "
                "a TAB as \\t, a newline as \\n, a carriage return as \\r, and SQL NULL as \\N "
                "(an empty string stays empty)")
_TSV_ESC = str.maketrans({"\\": "\\\\", "\t": "\\t", "\n": "\\n", "\r": "\\r"})


def tsv_cell(value) -> str:
    """One TSV cell that cannot split its row: see `TSV_ESCAPING`.

    MEASURED 2026-11-14: 4 of 80,533 `texts` rows hold a TAB and 52 a NEWLINE (52 rows in all), and `sql`
    printed those 52 rows as 173 lines. A lossy scrub (replace with a space) would make the cell unrecoverable, and
    leaving backslashes alone would make a literal `\\t` and a real TAB print the same."""
    if value is None:
        return "\\N"
    return str(value).translate(_TSV_ESC)


def _fmt_chain(chain_json: str | None) -> str:
    if not chain_json:
        return "base"
    return " → ".join(f"{s} {op}" + (f":{ln}" if ln else "")
                      for s, op, ln in json.loads(chain_json))


# --- CLI ----------------------------------------------------------------------

@_paths.refuses_unconfigured
@_closedpipe.quiet_exit
def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass  # silent-ok: console encoding shim. Failure means the default codec
        # stays; it affects how output LOOKS, never what was examined.
    p = argparse.ArgumentParser(
        prog="x4effective",
        description="Browse the effective merged values of every X4 entity, with provenance.")
    p.add_argument("--version", action="version",
                   version=f"%(prog)s {__version__}")
    p.add_argument("--db", default=None,
                   help="effective store to read or build (default: $X4_EFFECTIVE_DB, or derived "
                        "from $X4_MODS / $X4_REGISTRY)")
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="(re)build the effective store")
    b.add_argument("--reference", default=str(_merge.REFERENCE),
                   help="unpacked base+DLC tree to build from (default: the configured reference tree)")
    # Derived, never re-typed: this default was a hardcoded "ware,macro,job" and
    # adding a kind to BUILDABLE_KINDS silently did not build it. Two sources of
    # truth for one list is the same defect class as five copies of the DLC walk.
    b.add_argument("--kinds", default=",".join(BUILDABLE_KINDS),
                   help="comma-separated entity kinds to build (default: %(default)s)")

    lsp = sub.add_parser("ls", help="list entities of a kind")
    lsp.add_argument("kind", help="entity kind as stored, e.g. ware, macro, job")
    lsp.add_argument("--class", dest="klass", default=None,
                     help="only entities of this class (the store's class column)")
    lsp.add_argument("--filter", default=None, help="substring match on name")
    lsp.add_argument("--modified-only", action="store_true",
                     help="only entities a MOD changed -- the entity, any of its "
                          "attributes, or a removal in its own file; base/DLC-only rows "
                          "are hidden")
    lsp.add_argument("--limit", type=int, default=200,
                     help="rows to print; the total is still counted (default: %(default)s)")

    sh = sub.add_parser("show", help="all props + provenance for one entity")
    sh.add_argument("kind", help="entity kind as stored, e.g. ware, macro, job")
    sh.add_argument("name", help="entity name (its id)")

    at = sub.add_parser("attr", help="one prop across all entities of a class")
    at.add_argument("kind", help="entity kind as stored, e.g. ware, macro, job")
    at.add_argument("prop", help="property key as the store spells it, e.g. hull.max "
                                 "(macro keys carry no properties. prefix)")
    at.add_argument("--class", dest="klass", default=None,
                    help="only entities of this class (the store's class column)")
    at.add_argument("--sort", choices=["num", "name"], default="name",
                    help="order by numeric value or by entity name (default: %(default)s)")
    at.add_argument("--limit", type=int, default=200,
                    help="rows to print; the total is still counted (default: %(default)s)")

    ws = sub.add_parser("who-sets", help="provenance chain for an entity['s prop]")
    ws.add_argument("kind", help="entity kind as stored, e.g. ware, macro, job")
    ws.add_argument("name", help="entity name (its id)")
    ws.add_argument("prop", nargs="?",
                    help="one property; omit it for the entity-level provenance chain")

    dm = sub.add_parser("diff-mod", help="every value a mod wins")
    dm.add_argument("folder", help="the mod's folder name, as it appears as a provenance origin")
    dm.add_argument("--limit", type=int, default=500,
                    help="rows to print; the total is still counted (default: %(default)s)")

    du = sub.add_parser("dump", help="live effective XML for ANY vpath (incl. md/, aiscripts/)")
    du.add_argument("vpath", help="path inside the game tree, e.g. libraries/wares.xml")
    du.add_argument("--reference", default=str(_merge.REFERENCE),
                    help="unpacked base+DLC tree to build from (default: the configured reference tree)")
    du.add_argument("--chain", action="store_true", help="also print the file-level source chain")
    du.add_argument("--annotate", action="store_true",
                    help="mark every node an overlay changed with a comment naming the mod, op and "
                         "patch line (removals listed in a header); implies --chain. Records who WON "
                         "each node, not who introduced it (F64); after a whole-file replace no node "
                         "is annotated and the header names the replacing mod; no attribute history "
                         "is kept inside a replaced subtree (F338)")

    sq = sub.add_parser("sql", help="read-only SELECT against the store",
                        description=f"Run one read-only query. Default output is TSV: {TSV_ESCAPING}. "
                                    "--json prints the exact values instead.")
    sq.add_argument("query", help="one read-only SELECT or WITH statement (anything else is refused)")
    sq.add_argument("--json", action="store_true",
                    help="print {schema, columns, rows} as one JSON object, values exact and NULL as null "
                         "(default: escaped TSV, no header row)")

    sub.add_parser("coverage", help="what this store DOES and does not index "
                                    "(so a negative can carry its denominator)")

    fd = sub.add_parser("find", help="entities whose in-game NAME contains TEXT (resolves {page,id} to English); "
                                     "exit 0 a match, 1 none among the names searched, 3 nothing to search")
    fd.add_argument("text", help="part of the name the player sees, e.g. 'M0' or 'omega' (case-insensitive)")
    fd.add_argument("--kind", default="macro", help="entity kind to search (default: %(default)s)")
    fd.add_argument("--class", dest="klass", default=None,
                    help="only entities of this class, e.g. ship_xl (the store's class column)")
    fd.add_argument("--limit", type=int, default=50,
                    help="rows to print; the total is still counted (default: %(default)s)")

    cd = sub.add_parser(
        "card", help="one macro's identity: in-game name and description, weapon system, what it fires, "
                     "fitting tags and size, ware and price, and which loadouts.xml entries and ship "
                     "macros name it (loadoutrules are not indexed), each value with the source that "
                     "set it; exit 0 card printed, 1 no such macro",
        description="Print the facts that classify one macro (a weapon, turret, missile, shield, engine, "
                    "or any other), each value with the source that WON it: a mod, or 'no override, "
                    "still vanilla' (base or a DLC). A field is resolved, ABSENT (the store holds the "
                    "entity and it has no such value) or NOT RESOLVED (a reference the store cannot "
                    "follow), never blank. Text prints as one quoted JSON string literal per line; a "
                    "t-file that writes a literal backslash-n shows it as \\\\n, not as a line break. "
                    "Carriers are literal mentions in libraries/loadouts.xml and ship macros only: "
                    "loadoutrules, which fit most NPC ships, are not indexed, so none found is NOT RESOLVED. "
                    "For a missile launcher or missile turret, 'fires' is only the default bullet; the "
                    "ammunition tags decide what it loads. --json carries the store's freshness verdict. "
                    "Exit 0 the card was printed (a field may still be NOT RESOLVED), 1 no macro of "
                    "that name is in the store, 2 the store is unreadable.")
    cd.add_argument("macro", help="the macro's name (its id), e.g. turret_arg_m_flak_01_mk1_macro; a ware "
                                  "id is pointed at its macro")
    cd.add_argument("--json", action="store_true",
                    help="print the card as one JSON object, schema x4effective.card/1, every carrier "
                         "included (default: text)")
    cd.add_argument("--limit", type=int, default=20,
                    help="carriers to print in the text form; the total is still counted, 0 for all "
                         "(default: %(default)s)")

    args = p.parse_args(argv)
    db = Path(args.db) if args.db else _registry.require(
        effective_db(), "the effective-store location",
        "set X4_EFFECTIVE_DB or X4_MODS (or X4_REGISTRY), or pass --db")

    if args.cmd == "build":
        cfg = _merge.Config(reference=Path(args.reference))
        kinds = tuple(k.strip() for k in args.kinds.split(",") if k.strip())
        try:
            build(cfg, db, kinds=kinds, progress=lambda s: print(f"  {s}", file=sys.stderr))
        except _inputs.SnapshotRefused as exc:
            # The inputs kept moving while they were copied, or could not be copied: a
            # REFUSAL (exit 2), never a failed build -- the existing store is unchanged.
            print(f"x4effective build: REFUSED: {exc}", file=sys.stderr)
            return 2
        except (ValueError, OSError) as exc:
            # A bad --kinds and a lost install race are both ordinary operator
            # errors with an actionable message; a traceback would bury it.
            print(f"x4effective build: {exc}", file=sys.stderr)
            return 2
        return 0
    if args.cmd == "dump":
        return _cmd_dump(args)

    # v4.0.0 review R5-2: the store-failure label ("unreadable ... Rebuild") belongs to
    # STORE failures only -- opening it, its schema and freshness metadata, and SQLite errors
    # while reading it. It used to wrap every OSError/ValueError a command raised, so
    # `x4effective ls ware | head` (BrokenPipeError IS an OSError) told the user to rebuild a
    # healthy store, and a command bug read as store damage.
    con = None
    try:
        con = _connect(db)
        return _read_store(con, args)
    except (sqlite3.Error, OSError, StoreMetadataError) as exc:
        # An OSError after the store opened is the COMMAND's; a closed reader is OutputClosed (an OSError too),
        # and _closedpipe.quiet_exit takes it from here.
        if con is not None and not isinstance(exc, (sqlite3.Error, StoreMetadataError)):
            raise
        print(f'effective store unreadable or incompatible: {db}: {exc}\n'
              'Rebuild: uv run x4effective build', file=sys.stderr)
        return 2
    except ValueError as exc:
        if con is not None:
            raise          # a command's own ValueError is a bug, never store damage
        print(f'effective store unreadable or incompatible: {db}: {exc}\n'
              'Rebuild: uv run x4effective build', file=sys.stderr)
        return 2
    finally:
        if con is not None:
            con.close()


class StoreMetadataError(ValueError):
    """The store's freshness metadata is damaged: a STORE failure, unlike a command's own
    ValueError."""


def _read_store(con, args) -> int:
    # Printed on EVERY read command until the store is rebuilt. A stale store is
    # not an absence and not a non-answer -- it is an answer about a world that
    # has moved on, and these are the commands a modlist decision leans on.
    try:
        _stale = store_freshness(con)
    except StoreMetadataError:
        raise
    except (TypeError, AttributeError, KeyError, ValueError) as exc:
        # A SQLite file may have a valid schema but damaged JSON freshness data.
        # Convert only this metadata boundary; SQL/user-command errors keep their
        # existing contracts in the dispatcher below.
        raise StoreMetadataError(f'invalid freshness metadata: {exc}') from exc
    args.freshness = _stale
    if not _stale.fresh:
        print(_stale.banner("the effective store"), file=sys.stderr)
        print("!! Rebuild:  uv run x4effective build", file=sys.stderr)

    if args.cmd == "ls":
        return _cmd_ls(con, args)
    if args.cmd == "show":
        return _cmd_show(con, args)
    if args.cmd == "attr":
        return _cmd_attr(con, args)
    if args.cmd == "who-sets":
        return _cmd_who_sets(con, args)
    if args.cmd == "diff-mod":
        return _cmd_diff_mod(con, args)
    if args.cmd == "sql":
        return _cmd_sql(con, args)
    if args.cmd == "coverage":
        return _cmd_coverage(con, args)
    if args.cmd == "find":
        return _cmd_find(con, args)
    if args.cmd == "card":
        return _cmd_card(con, args)
    return 2


def freshness_json(args) -> dict:
    """The store's freshness for a --json reader, who never sees the stderr banner: the banner's verdict
    (FRESH, or STALE for both a stale and an UNKNOWN store) and its reasons verbatim, which say UNKNOWN
    where it is unknown."""
    v = getattr(args, "freshness", None)
    if v is None:
        return {"fresh": False, "verdict": "STALE", "reasons": ["freshness was not checked"]}
    return {"fresh": bool(v.fresh), "verdict": "FRESH" if v.fresh else "STALE", "reasons": list(v.reasons)}


def _cmd_card(con, args) -> int:
    """`card`: see `x4validate._effectivecard`. Exit 0 printed, 1 no such macro."""
    from x4validate import _effectivecard
    ent = _one_entity(con, "macro", args.macro)
    if ent is None:
        print(f"no macro named {args.macro!r} in the store -- this is NOT proof that nothing defines it.",
              file=sys.stderr)
        ware = con.execute("SELECT a.value FROM attrs a JOIN entities e ON e.id=a.entity_id WHERE "
                           "e.kind='ware' AND e.name=? AND a.prop='component.ref' ORDER BY e.id LIMIT 1",
                           (args.macro,)).fetchone()
        if ware:
            print(f"  {args.macro!r} is a WARE; its macro is {ware[0]!r}: "
                  f"`x4effective card {ware[0]}`", file=sys.stderr)
        print(f"  {scope_note()}", file=sys.stderr)
        return 1
    doc = _effectivecard.card(con, ent)
    if args.json:
        doc = {"schema": doc["schema"], "freshness": freshness_json(args), **doc}
        print(json.dumps(doc, ensure_ascii=False, indent=1))
        return 0
    for line in _effectivecard.render(doc, args.limit):
        print(line)
    print(_ADVISORY)
    return 0


#: Name-bearing properties searched by `find`, in display priority order.
NAME_PROPS = ("identification.name", "identification.basename", "identification.shortname", "@name")


def _cmd_find(con, args) -> int:
    """Match TEXT against resolved display names. A zero carries its denominator; an unresolvable name
    is counted and shown as written, never dropped (it is still searchable by its raw text). Exit 0 a
    match, 1 names were searched and none matched, 3 the filter left no name to search: a non-answer, which
    says how many entities it covered and which kinds do carry names. Entities are not unique by id (the
    live store has macros on several vpaths), so each is listed and counted, and the shared ones are marked."""
    from x4validate import _text
    needle = (args.text or "").strip().lower()
    if not needle:
        print("refusing: an empty name matches everything; pass part of a name", file=sys.stderr)
        return 2
    if _reject_unknown_kind(con, args.kind):
        return 2
    texts = _text.load(con)
    if not texts:
        print("this store has no display-text table (built before `find` existed, or with no t-files): "
              "rebuild with `uv run x4effective build`", file=sys.stderr)
        return 2
    res = _text.Resolver(texts)
    sql = ("SELECT e.id, e.name, e.klass, e.origin, e.vpath, a.prop, a.value FROM entities e JOIN attrs a "
           "ON a.entity_id = e.id WHERE e.kind = ? AND a.prop IN ({})".format(",".join("?" * len(NAME_PROPS))))
    params: list = [args.kind, *NAME_PROPS]
    if args.klass:
        sql += " AND e.klass = ?"
        params.append(args.klass)
    named: dict[int, dict] = {}
    statuses: dict[str, int] = {}
    for eid, name, klass, origin, vpath, prop, raw in con.execute(sql, params):
        shown, status = res.value(raw or "")
        entry = named.setdefault(eid, {"name": name, "klass": klass, "origin": origin, "vpath": vpath,
                                       "names": {}, "status": "ok"})
        entry["names"][prop] = (shown, raw)
        if status not in ("ok", "literal"):
            entry["status"] = status
    for e in named.values():
        statuses[e["status"]] = statuses.get(e["status"], 0) + 1
    scope = f"{args.kind}" + (f" class {args.klass}" if args.klass else "")
    if not named:
        return _find_nothing_named(con, args, scope)
    copies: dict[str, int] = {}
    for e in named.values():
        copies[e["name"]] = copies.get(e["name"], 0) + 1
    hits = []
    for _eid, e in sorted(named.items(), key=lambda kv: (kv[1]["name"], kv[0])):
        # Match on ANY name-bearing property (the id included), but always DISPLAY the best player-facing
        # one: a hit on the macro id must still show "M0", which is the point of the command.
        if any(needle in shown.lower() or needle in raw.lower() for shown, raw in e["names"].values()):
            best = next(p for p in NAME_PROPS if p in e["names"])
            hits.append((e, e["names"][best][0]))
    for e, shown in hits[:args.limit if args.limit > 0 else None]:
        flag = "" if e["status"] == "ok" else f"  [{e['status']} reference]"
        others = copies[e["name"]] - 1
        dup = "\t" + tsv_cell(f"[shares this id with {others} more: {e['vpath']}]") if others else ""
        # Every cell escaped (`tsv_cell`): the shown name is free text from a t-file, and a TAB in it
        # shifted the row.
        print(f"{tsv_cell(e['name'])}\t{tsv_cell(e['klass'] or '')}\t{tsv_cell(e['origin'])}\t"
              f"{tsv_cell(shown + flag)}{dup}")
    unresolved = sum(n for s, n in statuses.items() if s != "ok")
    shared = sum(1 for n in copies.values() if n > 1)
    print(f"\n{len(hits)} match(es) for {args.text!r} among {len(named)} named {scope} entit(ies); "
          f"{len(named) - unresolved} fully resolved, {unresolved} with an unresolvable reference "
          "(matched on their raw text)"
          + (f"; {shared} id(s) are on more than one entity" if shared else "")
          + (f"; showing {args.limit}" if 0 < args.limit < len(hits) else ""),
          file=sys.stderr)
    return 0 if hits else 1


def _find_nothing_named(con, args, scope: str) -> int:
    """The filter left no name to search, so "0 matches" would be an absence nobody measured."""
    sql = "SELECT count(*) FROM entities WHERE kind = ?"
    params = [args.kind]
    if args.klass:
        sql += " AND klass = ?"
        params.append(args.klass)
    total = con.execute(sql, params).fetchone()[0]
    marks = ",".join("?" * len(NAME_PROPS))
    kinds = con.execute(
        "SELECT e.kind, count(DISTINCT e.id) FROM entities e JOIN attrs a ON a.entity_id = e.id "
        f"WHERE a.prop IN ({marks}) GROUP BY e.kind ORDER BY 2 DESC", NAME_PROPS).fetchall()
    print(f"NOT SEARCHED: 0 of {total} {scope} entit(ies) carry a name ({', '.join(NAME_PROPS)}), so this says "
          "nothing about whether that name exists.", file=sys.stderr)
    if kinds:
        print("  kinds with names in this store: " + ", ".join(f"{k} ({n})" for k, n in kinds)
              + f"; try `x4effective find {args.text!r} --kind {kinds[0][0]}`", file=sys.stderr)
    else:
        print("  no kind in this store carries a name: rebuild with `uv run x4effective build`", file=sys.stderr)
    return 3


def _known_kinds(con) -> list[str]:
    return [r[0] for r in con.execute(
        "SELECT DISTINCT kind FROM entities ORDER BY kind").fetchall()]


def _reject_unknown_kind(con, kind: str) -> bool:
    """True (and prints) if *kind* is not a stored kind.

    Without this an unknown kind reads as a confident empty answer: `ls ship`
    printed "0 ship(s)" — which looks like "this game has no ships" rather than
    "there is no such kind". Same false-negative shape as a validator reporting OK
    because it examined nothing.

    ⚠ The hint below is for a PARTIAL build. A full build now stores kind='ship'
    (MEASURED 2026-08-27: 514 entities), plus 'station' and 'module', so for those
    three this branch is unreachable — but `--kinds` can build a subset, which is
    exactly when the hint earns its place, so it stays. What had rotted was this
    docstring's claim that ships are stored ONLY as kind='macro': a ship's balance
    props do live on kind='macro' (hull.max: 1,973 values there, 0 on kind='ship'),
    but the kind itself exists, so the guard passes the name through and the
    unknown-PROP guard is what has to catch it.
    """
    kinds = _known_kinds(con)
    if kind in kinds:
        return False
    print(f"unknown kind {kind!r} — stored kinds are: {', '.join(kinds) or '(store is empty; run build)'}",
          file=sys.stderr)
    if kind in {"ship", "engine", "shield", "turret", "weapon", "station", "module"}:
        print(f"       ships/equipment are stored as kind 'macro' "
              f"(try: ls macro --filter {kind}) and as kind 'ware'", file=sys.stderr)
    return True


def _reject_unknown_class(con, kind: str, klass: str | None) -> bool:
    """True (and prints) if *klass* was given and no entity of *kind* has it: a misspelled
    class read as "0 macro(s)", a zero about the name rather than about the game."""
    if not klass:
        return False
    have = [r[0] for r in con.execute(
        "SELECT DISTINCT klass FROM entities WHERE kind=? ORDER BY klass", (kind,)) if r[0]]
    if klass in have:
        return False
    print(f"no {kind} has class {klass!r} — stored classes are: "
          f"{', '.join(have) or '(none: this kind has no class)'}", file=sys.stderr)
    return True


def _reject_unknown_prop(con, kind: str, prop: str) -> bool:
    """True (and prints) if no entity of *kind* carries *prop*.

    The companion to _reject_unknown_kind, and it was missing from the one command
    that needed it most. `attr` printed "0 value(s) for properties.hull.max" and
    exited 0 -- a confident zero over a key that cannot exist, which reads as "no
    mod sets this" rather than "you spelled it the way the store does not".

    The predictable wrong guess is the <properties> wrapper: for MACRO entities the
    store strips it (`hull.max`), because emitting both was F9. A parallel session
    hand-rolled a flatten that kept it, matched only the keys living OUTSIDE
    <properties>, and reported 2.6% where the truth was 65.4% -- plausible and
    self-consistent, so nothing looked wrong.

    The strip is NOT universal: MEASURED 6,842 rows keep a `properties.` prefix,
    all of them kind='mapdataset' (`properties.area.sunlight`), with 0 duplicate
    pairs. So the suggestion is looked up IN THE STORE rather than derived from a
    rule -- a blanket strip would be wrong for every one of those rows.
    """
    hit = con.execute("SELECT COUNT(*) FROM attrs a JOIN entities e ON e.id=a.entity_id "
                      "WHERE e.kind=? AND a.prop=?", (kind, prop)).fetchone()[0]
    if hit:
        return False
    total = con.execute("SELECT COUNT(DISTINCT a.prop) FROM attrs a "
                        "JOIN entities e ON e.id=a.entity_id WHERE e.kind=?",
                        (kind,)).fetchone()[0]
    print(f"no {kind} carries prop {prop!r} - that kind has {total} distinct prop(s)",
          file=sys.stderr)
    for alt in _prop_suggestions(con, kind, prop):
        n = con.execute("SELECT COUNT(*) FROM attrs a JOIN entities e ON e.id=a.entity_id "
                        "WHERE e.kind=? AND a.prop=?", (kind, alt)).fetchone()[0]
        print(f"       did you mean {alt!r}? ({n} value(s))", file=sys.stderr)
    # A prop can be real and the KIND can be real while the pair matches nothing:
    # `attr ship hull.max` is 0 rows because hull.max is a macro prop. Rejecting
    # without saying where it DOES live leaves the caller as stuck as the zero did.
    elsewhere = con.execute(
        "SELECT e.kind, COUNT(*) FROM attrs a JOIN entities e ON e.id=a.entity_id "
        "WHERE a.prop=? AND e.kind != ? GROUP BY e.kind ORDER BY 2 DESC LIMIT 3",
        (prop, kind)).fetchall()
    for row in elsewhere:
        print(f"       {prop!r} is carried by kind {row[0]!r} ({row[1]} value(s))",
              file=sys.stderr)
    return True


def _repeated_element_note(con, kind: str, prop: str, klass: str | None) -> str | None:
    """Who holds *prop* under a bracketed key, or None.

    An element with same-named siblings is stored as `production[<name>].time`, so asking
    for `production.time` counts only the entities that have one <production>."""
    if "[" in prop:
        return None    # the caller named one of the repeated elements
    rows = con.execute(
        "SELECT a.prop, a.entity_id FROM attrs a JOIN entities e ON e.id=a.entity_id "
        "WHERE e.kind=? AND a.prop LIKE '%[%' AND a.prop LIKE ?"
        + (" AND e.klass=?" if klass else ""),
        (kind, "%." + prop.rsplit(".", 1)[-1], *([klass] if klass else []))).fetchall()
    hits = [(p, ent) for p, ent in rows if re.sub(r"\[[^\]]*\]", "", p) == prop]
    if not hits:
        return None
    return (f"NOT in this count: {len({ent for _p, ent in hits})} {kind}(s) hold it under a "
            f"repeated element, stored with a bracketed key such as {hits[0][0]!r} "
            f"({len(hits)} value(s))")


def _prop_suggestions(con, kind: str, prop: str, limit: int = 3) -> list[str]:
    """Stored props for *kind* a caller plausibly meant. Store-derived, never a rule."""
    out: list[str] = []
    cand = (prop[len("properties."):] if prop.startswith("properties.")
            else "properties." + prop)
    r = con.execute("SELECT 1 FROM attrs a JOIN entities e ON e.id=a.entity_id "
                    "WHERE e.kind=? AND a.prop=? LIMIT 1", (kind, cand)).fetchone()
    if r is not None:
        out.append(cand)
    # The same key in another case is the closest guess, so it comes before keys that
    # merely end alike (`Hull.Max` suggested `cargo.max` and never `hull.max`).
    out += [p for (p,) in con.execute(
        "SELECT DISTINCT a.prop FROM attrs a JOIN entities e ON e.id=a.entity_id "
        "WHERE e.kind=? AND a.prop = ? COLLATE NOCASE", (kind, prop)) if p not in out]
    # last-segment match catches the other half of the guesses (`max` for `hull.max`)
    tail = prop.rsplit(".", 1)[-1]
    for (p,) in con.execute(
            "SELECT DISTINCT a.prop FROM attrs a JOIN entities e ON e.id=a.entity_id "
            "WHERE e.kind=? AND (a.prop = ? OR a.prop LIKE ?) ORDER BY a.prop LIMIT ?",
            (kind, tail, "%." + tail, limit)):
        if p not in out:
            out.append(p)
    return out[:limit]


#: SQL predicate: does the provenance chain in column *col* name a MOD? "A mod" is
#: the store's own `mods` table -- the active extensions the build merged, which by
#: construction never includes a DLC (`_registry.mods` skips them) -- never a folder-
#: name prefix test. Base and DLC sources are therefore not "modified".
def _chain_names_a_mod(col: str) -> str:
    return (f"({col} IS NOT NULL AND EXISTS (SELECT 1 FROM json_each({col}) j "
            f"WHERE json_extract(j.value, '$[0]') IN (SELECT folder FROM mods)))")


#: An entity is MODIFIED when a mod appears in the provenance of the entity itself,
#: of ANY of its attributes, or of a removal recorded against its file when that file
#: holds only this entity (a removal in a shared file such as wares.xml cannot be
#: tied to one entity from the store -- `_removal_note` says the same).
#: AUDIT-2026-09-24 AN-3: this used to be `entities.chain IS NOT NULL`, which hid
#: every attribute-only mod change (1,449 entities on the audit store) and listed
#: every DLC-only entity as modified.
_MODIFIED_SQL = (
    "(" + _chain_names_a_mod("entities.chain")
    + " OR EXISTS (SELECT 1 FROM attrs a WHERE a.entity_id = entities.id AND "
    + _chain_names_a_mod("a.chain") + ")"
    + " OR (EXISTS (SELECT 1 FROM removed r WHERE r.vpath = entities.vpath AND "
      "r.source IN (SELECT folder FROM mods))"
      " AND (SELECT count(*) FROM entities e2 WHERE e2.vpath = entities.vpath) = 1))")


def _modifying_mods(con, ent_id: int, ent_chain: str | None, vpath: str) -> list[str]:
    """The mods in one entity's provenance (entity, attributes, sole-entity removals),
    the entity's own chain first, then by how many values each one last set."""
    mods = {r[0] for r in con.execute("SELECT folder FROM mods")}
    order: dict[str, int] = {}
    for s, *_ in json.loads(ent_chain or "[]"):
        if s in mods:
            order.setdefault(s, 10 ** 9)
    for (chain,) in con.execute("SELECT chain FROM attrs WHERE entity_id=? AND chain IS "
                                "NOT NULL", (ent_id,)):
        for s in {e[0] for e in json.loads(chain)} & mods:
            order[s] = order.get(s, 0) + 1
    if con.execute("SELECT count(*) FROM entities WHERE vpath=?", (vpath,)).fetchone()[0] == 1:
        for (s,) in con.execute("SELECT DISTINCT source FROM removed WHERE vpath=?", (vpath,)):
            if s in mods:
                order.setdefault(s, 0)
    return sorted(order, key=lambda s: (-order[s], s))


def _sql_limit(limit: int) -> int:
    """`--limit` as a SQLite `LIMIT ?` parameter.

    `_count_line`'s own TRUNCATED message tells the user "use --limit N (or 0) for
    all" -- but SQLite's `LIMIT 0` returns ZERO rows, not unlimited. SQLite treats a
    NEGATIVE limit as "no limit" (this is a bound parameter, not literal SQL text,
    so -1 is safe to pass straight through), so 0 is translated to -1 here and
    every other value passes through unchanged.
    """
    return -1 if limit == 0 else limit


def _cmd_ls(con, args) -> int:
    if _reject_unknown_kind(con, args.kind) or _reject_unknown_class(con, args.kind, args.klass):
        return 2
    q = "SELECT id, name, klass, vpath, origin, chain FROM entities WHERE kind=?"
    params: list = [args.kind]
    if args.klass:
        q += " AND klass=?"
        params.append(args.klass)
    if args.filter:
        q += " AND name LIKE ?"
        params.append(f"%{args.filter}%")
    if args.modified_only:
        q += " AND " + _MODIFIED_SQL
    total = con.execute(q.replace("SELECT id, name, klass, vpath, origin, chain",
                                  "SELECT count(*)"), params).fetchone()[0]
    q += " ORDER BY name LIMIT ?"
    params.append(_sql_limit(args.limit))
    rows = con.execute(q, params).fetchall()
    for r in rows:
        # The marker names the MODS in this entity's provenance -- not the entity's
        # own origin, which is `base` for an attribute-only change and a DLC for a
        # DLC-only entity (AN-3). No marker = no mod touched it.
        who = _modifying_mods(con, r["id"], r["chain"], r["vpath"])
        mod = "" if not who else "  ← " + ", ".join(who[:3]) + (
            f" +{len(who) - 3}" if len(who) > 3 else "")
        print(f"{r['name']:<44} {r['klass']:<16}{mod}")
    print(f"\n{_count_line(len(rows), total, f'{args.kind}(s)')}  ·  {_ADVISORY}")
    return 0


def scope_note() -> str:
    """What this store DOES and does NOT index, in one line.

    A query that misses must never read like "no mod changes this". MEASURED
    2026-08-12: 3,349 of 7,995 corpus macros are outside the store -- the galaxy
    map (~1,371: zones, sectors, clusters, highways) and characters/npc (~1,810)
    -- while balance-relevant classes are 99.0% covered. Neither number is
    guessable from a bare "not found".
    """
    return (f"scope: {len(LIBRARY_REGISTRIES)} registry kinds from libraries/*.xml "
            f"({', '.join(sorted(LIBRARY_REGISTRIES))}), plus macro and component "
            f"per-file from assets/**. "
            f"NOT indexed: galaxy-map macros (zone/sector/cluster/highway); character & npc "
            f"MACROS (distinct from the `character` registry, which IS indexed); the structured "
            f"library documents god/parameters/loadoutrules/camerasettings; a component's "
            f"geometry (source/layers — indexing it measured 148x the whole store); and Lua "
            f"(never analysed by any tool). "
            f"See docs/BLIND-SPOTS.md for the measured denominators.")


def _cmd_coverage(con, args) -> int:
    """Answer 'what can this tool NOT see?' as a command, not as archaeology.

    Mirrors BaseX's coverage-<db>.json: the point is that scope is queryable, so a
    negative can carry its denominator instead of being taken on trust.
    """
    meta = dict(con.execute("SELECT key, value FROM meta"))
    print("x4effective coverage")
    print(f"  store           : {meta.get('active_mods', '?')} active mods indexed")
    ents = con.execute("SELECT kind, count(*) FROM entities GROUP BY kind ORDER BY 2 DESC").fetchall()
    total = sum(r[1] for r in ents)
    print(f"  entities        : {total}")
    for kind, n in ents:
        print(f"      {kind:<12} {n}")
    print(f"  attributes      : "
          f"{con.execute('SELECT count(*) FROM attrs').fetchone()[0]}")
    origins = con.execute("SELECT count(DISTINCT origin) FROM entities").fetchone()[0]
    print(f"  distinct origins: {origins}")

    # THE DROPPED OVERLAYS, WHICH NOTHING READ. `_write_db` has persisted
    # `dropped_overlays` since 0bb435f, on the stated grounds that build-time progress
    # "scrolls past and is gone" and "a reader can now ask the store itself whether it
    # was built over work that did not happen". MEASURED by the v3.1.0 release
    # reviewer: no shipped reader asked. The key was written, and read only by its own
    # test -- and THIS command, whose docstring is "answer 'what can this tool NOT
    # see?' as a command, not as archaeology", was silent about it.
    #
    # That silence is the expensive kind: an overlay the merge could not READ leaves
    # the store recording origin='base' -- "still vanilla" -- in the same grammar it
    # uses for a verified base value, so `who-sets` answers confidently and wrongly.
    dropped = int(meta.get("dropped_overlays") or 0)
    print(f"  dropped overlays: {dropped}"
          + ("" if dropped else "   (none -- every overlay was readable)"))
    if dropped:
        samples = (meta.get("dropped_overlay_samples") or "").strip()
        print("      ⚠ THIS STORE WAS BUILT OVER WORK THAT DID NOT HAPPEN. Those "
              "overlays could not be")
        print("        read, so any value they would have set reads as its BASE value "
              "here, with")
        print("        origin='base' -- indistinguishable from a verified vanilla "
              "value.")
        if samples:
            # Stored as JSON; rendered ONE PER LINE. A raw list repr on one line is
            # technically the same information and unreadable, which is how a
            # disclosure gets skipped.
            try:
                items = _json.loads(samples)
            except ValueError:
                items = [samples]
            for item in items[:10]:
                print(f"        - {str(item).split(': ', 1)[0]}")
            if len(items) > 10:
                print(f"        ... and {len(items) - 10} more")
    if int(meta.get("refused_ops") or 0):
        print(f"  refused patches : {meta['refused_ops']} text patch(es) NOT applied (what the game does with them is not "
              "known); the text is stored unchanged")
        for item in _json.loads(meta.get("refused_op_samples") or "[]"):
            print(f"        - {item}")
    if "truncated_props" in meta:
        truncated = int(meta["truncated_props"] or 0)
        print(f"  truncated props : {truncated}"
              + ("" if truncated else "   (none -- every property subtree was indexed)"))
    else:
        truncated = 0
        print("  truncated props : unknown   (this store was built before they were counted; rebuild to know)")
    if truncated:
        print(f"      {truncated} property subtree(s) were deeper than the build's depth guard and are NOT "
              "in this store: a query about them answers from absence.")
        try:
            names = _json.loads(meta.get("truncated_prop_samples") or "[]")
        except ValueError:
            names = []
        for item in names[:10]:
            print(f"        - {item}")
        if truncated > len(names[:10]):
            print(f"        ... and {truncated - len(names[:10])} more")
    print()
    print(f"  {scope_note()}")
    return 0


def _one_entity(con, kind: str, name: str):
    """The entity for (kind, name) -- and a NAMED warning when there is more than one.

    `entities` has no UNIQUE constraint on (kind, name), and `fetchone()` with no
    ORDER BY took whichever row SQLite happened to return. MEASURED 2026-09-04 on the
    live store: 63 duplicated (kind, name) pairs of 23,159 entities -- 34 of them
    kind='macro', and ALL 34 disagree on vpath. `bullet_ter_turret_m_laser_01_mk1_macro`
    resolves to two rows with 24 and 18 properties; `cluster_sm3_background_macro` has
    SIX rows across six vpaths and two origins, five with chain NULL and one
    full-override -- so `who-sets` answered "ego_dlc_timelines full-override" on a
    coin toss.

    Ordered by id so the choice is at least deterministic, and the alternatives are
    printed, because a value silently chosen from several is the narrowing step this
    whole tool exists to announce.
    """
    rows = con.execute("SELECT * FROM entities WHERE kind=? AND name=? ORDER BY id",
                       (kind, name)).fetchall()
    if not rows:
        return None
    if len(rows) > 1:
        print(f"NOTE: {len(rows)} entities share ({kind}, {name!r}); showing the "
              f"lowest id. They are NOT interchangeable:", file=sys.stderr)
        # vpath ALONE cannot tell rows apart when they share a file: since issue #9
        # every same-named wildcard <icon> (`upgrade_*`: 8 on base + 8 DLC) is its own
        # entity in libraries/icons.xml. The class (an icon's texture) and the origin
        # are what distinguish them.
        keys = rows[0].keys()
        for r in rows:
            vp = r["vpath"] if "vpath" in keys else "?"
            klass = f"  class={r['klass']}" if "klass" in keys and r["klass"] else ""
            origin = f"  origin={r['origin']}" if "origin" in keys else ""
            print(f"      id={r['id']}  {vp}{klass}{origin}", file=sys.stderr)
        if "vpath" in keys and kind == "macro" and len({r["vpath"] for r in rows}) == 1:
            # Issue #17: same-named macros in ONE document are the copies a nested full
            # copy MERGES in. Ids follow document order (the store numbers entities as
            # it walks the merged tree), so the lowest id is copy [1].
            print(f"      these are {len(rows)} copies in ONE merged document; showing "
                  f"copy [1] (id={rows[0]['id']}). {_merge.COPY_ORDER_UNMEASURED[0].upper()}"
                  f"{_merge.COPY_ORDER_UNMEASURED[1:]}", file=sys.stderr)
    return rows[0]


def _cmd_show(con, args) -> int:
    ent = _one_entity(con, args.kind, args.name)
    if ent is None:
        if _reject_unknown_kind(con, args.kind):
            return 2
        print(f"no {args.kind} named {args.name!r} in the store — this is NOT proof "
              f"that nothing defines or changes it.", file=sys.stderr)
        print(f"  {scope_note()}", file=sys.stderr)
        return 1
    print(f"{args.kind} {ent['name']}  (class={ent['klass']})  vpath={ent['vpath']}")
    print(f"  entity origin: {_fmt_chain(ent['chain'])}")
    rows = con.execute(
        "SELECT prop, value, origin, chain FROM attrs WHERE entity_id=? ORDER BY prop",
        (ent["id"],)).fetchall()
    for r in rows:
        prov = "" if r["chain"] is None else f"   [{_fmt_chain(r['chain'])}]"
        print(f"  {r['prop']:<32} = {r['value']}{prov}")
    print(f"\n{len(rows)} properties  ·  {_ADVISORY}")
    return 0


def _cmd_attr(con, args) -> int:
    # Both arguments can be individually plausible while the PAIR matches nothing.
    # Without these, `attr zzznotakind hull.max` printed "0 value(s)" and exited 0.
    if _reject_unknown_kind(con, args.kind) or _reject_unknown_class(con, args.kind, args.klass):
        return 2
    if _reject_unknown_prop(con, args.kind, args.prop):
        return 1
    q = ("SELECT e.name, e.klass, a.value, a.value_num, a.origin, a.chain "
         "FROM attrs a JOIN entities e ON e.id=a.entity_id "
         "WHERE e.kind=? AND a.prop=?")
    params: list = [args.kind, args.prop]
    if args.klass:
        q += " AND e.klass=?"
        params.append(args.klass)
    total = con.execute(
        q.replace("SELECT e.name, e.klass, a.value, a.value_num, a.origin, a.chain",
                  "SELECT count(*)"), params).fetchone()[0]
    order = "a.value_num" if args.sort == "num" else "e.name"
    q += f" ORDER BY {order} LIMIT ?"
    params.append(_sql_limit(args.limit))
    rows = con.execute(q, params).fetchall()
    for r in rows:
        mod = "" if r["chain"] is None else f"  ← {r['origin']}"
        print(f"{r['name']:<44} {r['value']:>14}{mod}")
    print(f"\n{_count_line(len(rows), total, f'value(s) for {args.prop}')}  ·  {_ADVISORY}")
    repeated = _repeated_element_note(con, args.kind, args.prop, args.klass)
    if repeated:
        print(repeated)
    return 0


def _cmd_who_sets(con, args) -> int:
    ent = _one_entity(con, args.kind, args.name)
    if ent is None:
        if _reject_unknown_kind(con, args.kind):
            return 2
        print(f"no {args.kind} named {args.name!r}", file=sys.stderr)
        return 1
    if args.prop:
        r = con.execute("SELECT chain FROM attrs WHERE entity_id=? AND prop=?",
                        (ent["id"], args.prop)).fetchone()
        if r is None:
            print(f"no prop {args.prop!r} on {args.name}", file=sys.stderr)
            return 1
        print(f"{args.name}.{args.prop}: {_fmt_chain(r['chain'])}")
        _note = _winner_not_origin_note(ent["vpath"], r["chain"],
                                        kind=args.kind, name=ent["name"])
        if _note:
            print(_note)
    else:
        print(f"{args.name} (entity): {_fmt_chain(ent['chain'])}")
        _note = _winner_not_origin_note(ent["vpath"], ent["chain"],
                                        kind=args.kind, name=ent["name"])
        if _note:
            print(_note)
        _print_changed_props(con, ent, args)
    return 0


def _print_changed_props(con, ent, args) -> None:
    """Which of this entity's properties something other than base last set, by origin.

    The entity line above is the ENTITY's origin only. Asked "who set energycells?" it
    answered `base` while `show` revealed price.min and price.max set by a mod (cold E2E
    agent, 2026-09-14) -- a narrowing that did not announce itself. It is named in terms
    of ORIGIN, never "a mod": MEASURED over the real store the same day, 123,414 of the
    296,608 attributes with a non-base origin (42%) were last set by a DLC. `origin` is
    'base' exactly where `chain` is NULL (294,940 + 296,608 = all 591,548 rows).
    """
    rows = con.execute("SELECT prop, origin FROM attrs WHERE entity_id=? ORDER BY prop",
                       (ent["id"],)).fetchall()
    changed = [r for r in rows if r["origin"] != "base"]
    removals = _removal_note(con, ent)
    if not changed:
        print(f"  0 of {len(rows)} stored properties set by anything but base")
        print(removals or "  -- every stored property is its base value, and no removal is "
                          "recorded against its file.")
        return
    by_origin: dict[str, list[str]] = {}
    for r in changed:
        by_origin.setdefault(r["origin"], []).append(r["prop"])
    ranked = sorted(by_origin.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    print(f"  {len(changed)} of {len(rows)} properties were last set by something other "
          f"than base -- the line above is the ENTITY's origin only:")
    for origin, props in ranked[:5]:
        print(f"    {origin:<40} {len(props):>4}   e.g. {props[0]}")
    if len(ranked) > 5:
        print(f"    ... and {len(ranked) - 5} more origin(s)")
    print(f"  per property: `x4effective show {args.kind} {args.name}`, or "
          f"`x4effective who-sets {args.kind} {args.name} <prop>`")
    if removals:
        print(removals)


def _removal_note(con, ent) -> str | None:
    """Removals recorded against this entity's FILE, or None when there are none.

    A removed value is not a property: it is written to the `removed` table, not `attrs`. So
    counting properties alone called an entity "every property is still its base value"
    when a mod had removed one of its attributes (review, 2026-09-14). Rows are keyed by
    vpath and a positional node path, so they tie to ONE entity only when that file holds
    one. MEASURED on the real store: 108 vpaths carry removals -- 98 hold one entity, 9 hold
    several (shared libraries such as wares.xml), 1 holds none.
    """
    n, sources = con.execute("SELECT count(*), group_concat(DISTINCT source) FROM removed "
                             "WHERE vpath=?", (ent["vpath"],)).fetchone()
    if not n:
        return None
    who = ", ".join(sorted(set((sources or "").split(","))))
    shared = con.execute("SELECT count(*) FROM entities WHERE vpath=?",
                         (ent["vpath"],)).fetchone()[0]
    if shared <= 1:
        return (f"  and {n} removal(s) against this entity's file by {who} -- a removed value "
                f"is not stored as a property, so the count above cannot show it.")
    return (f"  and {n} removal(s) recorded against its file ({ent['vpath']}, shared by {shared} "
            f"entities) by {who} -- not attributable to one entity from the store.")


def _reject_unknown_origin(con, folder: str) -> bool:
    """True (and prints) if *folder* is not a stored origin.

    `diff-mod` was the one read command taking an identifier with NO guard, while its
    two siblings each carry a paragraph explaining that a confident zero over a name
    that CANNOT exist is the defect. MEASURED 2026-09-04 against the live store:
    `x4effective diff-mod zzznotamodatall` printed "0 value(s) won by
    zzznotamodatall", rc 0 -- which reads as "this mod overrides nothing" rather than
    "there is no such mod". The comment two lines below calls that count "the
    headline number a balance discussion turns on".

    Origins are trivially enumerable (base 294,940 / vro 62,673 / ... on this store),
    so there is no excuse for guessing at one.

    A mod the store merged is a real name even when no stored value is its own: one that
    only removes nodes, or only patches files the store does not index.
    """
    have = [r[0] for r in con.execute("SELECT origin, COUNT(*) FROM attrs GROUP BY origin "
                                      "ORDER BY 2 DESC, 1").fetchall() if r[0]]
    if folder in have or con.execute("SELECT 1 FROM mods WHERE folder=?", (folder,)).fetchone():
        return False
    print(f"{folder!r} is neither a stored origin nor an active mod, so '0 values won' would "
          f"be a statement about the NAME, not about the mod.", file=sys.stderr)
    near = [o for o in have if folder.lower() in o.lower() or o.lower() in folder.lower()]
    if near:
        print("  did you mean: " + ", ".join(sorted(near)[:8]), file=sys.stderr)
    else:
        print(f"  {len(have)} stored origin(s); the largest are: "
              + ", ".join(have[:8]), file=sys.stderr)
    return True


def _cmd_diff_mod(con, args) -> int:
    if _reject_unknown_origin(con, args.folder):
        return 2
    total = con.execute("SELECT COUNT(*) FROM attrs a JOIN entities e ON e.id=a.entity_id "
                        "WHERE a.origin=?", (args.folder,)).fetchone()[0]
    rows = con.execute(
        "SELECT e.kind, e.name, a.prop, a.value FROM attrs a "
        "JOIN entities e ON e.id=a.entity_id WHERE a.origin=? "
        "ORDER BY e.kind, e.name, a.prop LIMIT ?", (args.folder, _sql_limit(args.limit))).fetchall()
    for r in rows:
        print(f"{r['kind']:<6} {r['name']:<40} {r['prop']:<28} = {r['value']}")
    # "N value(s) won by X" is the headline number a balance discussion turns on;
    # printing the LIMIT as if it were the total makes that number wrong, not
    # merely the list incomplete.
    print(f"\n{_count_line(len(rows), total, f'value(s) won by {args.folder}')}  ·  {_ADVISORY}")
    # A removal is not a value, so it is in no row above.
    n_removed = con.execute("SELECT COUNT(*) FROM removed WHERE source=?",
                            (args.folder,)).fetchone()[0]
    removed = con.execute("SELECT vpath, node_path, op_line FROM removed WHERE source=? "
                          "ORDER BY vpath, op_line, node_path LIMIT ?",
                          (args.folder, _sql_limit(args.limit))).fetchall()
    for r in removed:
        print(f"removed {r['vpath']}  {r['node_path']}  (patch line {r['op_line']})")
    print(_count_line(len(removed), n_removed, f"removal(s) by {args.folder}"))
    if not total:
        print("The store holds library entries, macros and components. Changes to md/, aiscripts/ "
              "and t/ files are not recorded, so a mod that makes only those shows nothing here.")
    return 0


def _cmd_sql(con, args) -> int:
    q = args.query.strip()
    if not q.lower().startswith(("select", "with")):
        print("only SELECT/WITH queries allowed", file=sys.stderr)
        return 2
    try:
        cur = con.execute(q)
        rows = cur.fetchall()
    except sqlite3.Error as exc:
        if getattr(exc, 'sqlite_errorcode', 0) & 255 in (
                sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB,
                sqlite3.SQLITE_IOERR, sqlite3.SQLITE_CANTOPEN):
            raise
        print(f"sql error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        cols = [] if cur.description is None else [d[0] for d in cur.description]
        print(json.dumps({"schema": "x4effective.sql/1", "freshness": freshness_json(args),
                          "columns": cols, "rows": [list(r) for r in rows]}, ensure_ascii=False))
        return 0
    for r in rows:
        print("\t".join(tsv_cell(v) for v in r))
    if not rows:
        # On stderr, so the data stays empty for a pipe while a reader sees it ran.
        print("0 row(s). Stored kinds, classes and property keys are case-sensitive in SQL.",
              file=sys.stderr)
    return 0


def logical_vpath(vpath: str, mod_folders: set[str],
                  dlc_folders: set[str]) -> str | None:
    """LOGICAL (game) vpath for a PHYSICAL ``extensions/<mod>/<rel>`` disk path.

    Returns None -- meaning "leave it alone" -- when *vpath* is already logical,
    names a DLC, names a folder that is not an installed mod, or is double-nested.

    **Why a DLC is excluded rather than handled.** For a DLC,
    ``extensions/ego_dlc_split/md/story_split.xml`` IS the game vpath: the engine
    builds that document under that name, and `_effective.build_touch_map`
    deliberately does not rewrite it. For a MOD the identical shape is a path on
    disk with no engine meaning -- the document the engine builds is
    ``md/morerooms.xml``. That asymmetry is the engine's, not ours.

    **Double nesting mirrors ``build_touch_map`` (F305).** ``extensions/<modA>/
    extensions/<DLC>/<rel>`` -- modA ships a file at a DLC vpath and this patches
    modA's copy -- maps to ``extensions/<DLC>/<rel>``, the document the store keys it
    under (engine-opened, MEASURED 2026-10-19; see `_modfiles.logical_vpath`). With a
    MOD, or a folder that is not a known DLC, in the inner position it is still
    refused: that shape is unmeasured, and resolving it here would let the CLI answer
    a question the merge model declines to answer.

    *dlc_folders* is asked of ``Config.dlc_dirs()``, never guessed from an
    ``ego_dlc_`` name prefix: a prefix test cannot notice a DLC being added, and
    `tests/test_dlc_enumeration.py` bans the form because this workspace wrote
    that guess six times. The guard caught this function on its first run.

    MEASURED 2026-08-27 (F71): 1,713 of 3,257 touched vpaths are mod-owned, so a
    missing physical form rendered a *wrong form* as a confident *absence*.
    """
    parts = [p for p in vpath.replace("\\", "/").split("/") if p]
    if len(parts) < 3 or parts[0].lower() != "extensions":
        return None
    folder = parts[1].lower()
    if folder in {d.lower() for d in dlc_folders}:
        return None
    if folder not in {f.lower() for f in mod_folders}:
        return None
    if parts[2].lower() == "extensions":
        if len(parts) < 5 or parts[3].lower() not in {d.lower() for d in dlc_folders}:
            return None
    return "/".join(parts[2:])


def dlc_owned_vpath(vpath: str, sources: list[str], dlc_folders: set[str]) -> str | None:
    """The ``extensions/<dlc>/<vpath>`` document behind a bare path only one DLC supplied.

    Returns None -- "leave it alone" -- when *vpath* is already under ``extensions/``,
    when base supplies the file (a DLC diff over a base file is one document, addressed
    bare), or when no single DLC shipped it whole. Two DLC shipping the same path is
    refused rather than guessed.

    **Why it exists.** The engine builds a DLC's own file under ``extensions/<dlc>/...``
    and mods patch it there (see `logical_vpath` for the mirror case), but
    `_merge.build_effective` keeps a DLC out of ``owner_folders``, so the bare door never
    consults those patches and returns the UNPATCHED file as a complete answer. MEASURED
    2026-11-03: the bare form of VRO's repurposed Terran L beam returned vanilla's weapon.

    *dlc_folders* is asked of ``Config.dlc_dirs()``, never guessed from a name prefix.
    """
    parts = [p for p in vpath.replace("\\", "/").split("/") if p]
    if not parts or parts[0].lower() == "extensions" or "base" in sources:
        return None
    known = {d.lower() for d in dlc_folders}
    owners = [s.rsplit(":", 1)[0] for s in sources
              if s.endswith(":full") and s.rsplit(":", 1)[0].lower() in known]
    if len(owners) != 1:
        return None
    return f"extensions/{owners[0]}/" + "/".join(parts)


def _cmd_dump(args) -> int:
    # The spelling `_merge.build_effective` reads. The mod lookup below compares paths as
    # text, so a backslash found the game's file but none of the mods that patch it.
    args.vpath = args.vpath.replace("\\", "/").lstrip("/")
    cfg = _merge.Config(reference=Path(args.reference))
    mods = active_mods()
    # Not in the tree below, correctly -- and NAMED, or a value only that mod sets
    # would read as vanilla with nothing said (F139).
    left_out = _registry.dropped_note(mods)
    if left_out:
        print(f"NOT in this tree (the engine does not load it): {left_out}",
              file=sys.stderr)
    ordered = ordered_overlays(mods)
    model = _registry.model_note(mods)          # AFTER ordering: its records ride on mods
    if model:
        print(f"load-order model of this tree: {model}", file=sys.stderr)
    folder_to_path = {m["folder"]: p for m, p in ordered}
    touch = build_touch_map(ordered)
    ov = touchers_for(args.vpath, touch, folder_to_path)
    # F383: the effective index of every active root decides which document the engine loads
    # for a ship macro/component file a mod copies.
    roots = [p for _m, p in ordered]
    rec = Recorder()
    res = _merge.build_effective(args.vpath, cfg, extra_overlays=ov, recorder=rec,
                                 index_roots=roots)
    # Said whatever path form answers below: a nested patch the engine never opens.
    first_never, first_unmeasured = list(getattr(res, "never_opened", ())), list(res.unmeasured)

    # A miss may be the wrong FORM rather than an absence. Retry the logical vpath
    # -- but only AFTER the literal one has genuinely failed, so every path that
    # resolves today keeps resolving by exactly the route it does now.
    vpath, note_folder, note_alt = args.vpath, None, None
    if res.tree is None:
        alt = logical_vpath(args.vpath, {m["folder"] for m in mods},
                            {d.name for d in cfg.dlc_dirs()})
        if alt is not None:
            alt_rec = Recorder()
            alt_res = _merge.build_effective(
                alt, cfg, extra_overlays=touchers_for(alt, touch, folder_to_path),
                recorder=alt_rec, index_roots=roots)
            if alt_res.tree is not None:
                note_folder = [p for p in args.vpath.replace("\\", "/").split("/") if p][1]
                note_alt = alt
                vpath, res, rec = alt, alt_res, alt_rec

    if res.tree is None:
        print(f"no effective content for {args.vpath}", file=sys.stderr)
        for line in first_unmeasured:
            print(f"  {line}", file=sys.stderr)
        for item in first_never:
            print(f"  NEVER OPENED by the engine: {item}", file=sys.stderr)
        # An absence must not hide a document one path form away: a mod can ship a file
        # into a DLC's tree, and it then exists ONLY at extensions/<dlc>/<vpath>.
        rel = args.vpath.replace("\\", "/").lstrip("/").lower()
        here = sorted(k for k in touch if k.lower().startswith("extensions/")
                      and k.split("/", 2)[-1].lower() == rel
                      and k.split("/")[1].lower() in {d.name.lower() for d in cfg.dlc_dirs()})
        for k in here:
            print(f"  a document does exist at: {k}", file=sys.stderr)
        return 1
    # A HIT can be the wrong form too. Only when the DLC document really differs: with no
    # patch there the two answers are the same file, and a note would be noise. When a mod
    # ALSO ships the bare path there are two documents, and which one a macro uses is the
    # index's call, not this tool's, so the literal answer stands and the other is named.
    note_door, note_also = None, None
    if note_alt is None:
        dlc_folders = {d.name for d in cfg.dlc_dirs()}
        door = dlc_owned_vpath(vpath, res.sources, dlc_folders)
        if door is not None:
            door_rec = Recorder()
            door_res = _merge.build_effective(
                door, cfg, extra_overlays=touchers_for(door, touch, folder_to_path),
                recorder=door_rec, index_roots=roots)
            if door_res.tree is not None and len(door_res.sources) > 1:
                known = {d.lower() for d in dlc_folders}
                if all(s.split(":", 1)[0].lower() in known for s in res.sources):
                    note_door = door
                    vpath, res, rec = door, door_res, door_rec
                else:
                    note_also = (door, door_res.sources)
    # Printed whether or not --chain: resolving a reinterpreted path SILENTLY would
    # trade one confident-wrong answer for another.
    if note_alt is not None:
        print(f"<!-- note: '{note_folder}' is an installed MOD, not a DLC, so that is "
              f"a disk path, not a game vpath;")
        print(f"     interpreted as logical vpath '{note_alt}' -->")
    if note_door is not None:
        print(f"<!-- note: a DLC owns this file and mods patch it at the DLC path, which the "
              f"bare path does not reach;")
        print(f"     interpreted as '{comment_safe(note_door)}' -->")
    if note_also is not None:
        print(f"<!-- note: a separate document ALSO exists at "
              f"'{comment_safe(note_also[0])}' "
              f"(sources: {comment_safe(', '.join(note_also[1]))}); "
              f"index/macros.xml decides which one a macro uses -->")
    if args.chain or getattr(args, "annotate", False):
        print(f"<!-- {comment_safe('sources: ' + ', '.join(res.sources))} -->")
        if "base" not in res.sources and _effective.base_has(cfg, vpath):
            print(f"<!-- note: base+DLC ALSO supply {vpath}; "
                  f"sources show which WON, not which introduced it -->")
    # THE SKIP CHANNEL HAS A READER HERE TOO. `MergeResult.skipped` says in its own
    # docstring what its absence costs: "without this channel a malformed overlay is
    # indistinguishable from an absent one, and the resulting tree looks complete when
    # it is not". `_cmd_coverage` gained that reader in-arc (6c7b8ac); this sibling did
    # not, so a dropped overlay printed as a clean tree -- and with --chain the
    # `sources:` line OMITS it, which is worse than silence because it looks like an
    # enumeration.
    #
    # Disclosed unconditionally, not behind --chain: a caller who did not ask for the
    # chain is exactly the caller who will read this tree as whole.
    if res.skipped:
        print("<!-- INCOMPLETE: " + str(len(res.skipped)) + " overlay(s) could not be"
              " read and are NOT in this tree.")
        for item in res.skipped:
            print("       " + comment_safe(str(item)))
        print("     The engine cannot read them either, so what it loads differs from"
              " what this shows. -->")
    # Issue #17: a complete file that met an existing document is the MODEL's answer
    # (replacement / keyed union) with no engine measurement behind it. Unconditional,
    # like the skip channel above: the tree below looks exactly as certain either way.
    for line in res.unmeasured:
        print(f"<!-- UNMEASURED: {comment_safe(line)} -->")
    # F383: layers at this path the engine never opens, so none of their ops is in the tree.
    # Unconditional, like the two channels above.
    for item in dict.fromkeys(first_never + list(getattr(res, "never_opened", ()))):
        print(f"<!-- NEVER OPENED by the engine (not in this tree): {comment_safe(item)} -->")
    if first_never and not getattr(res, "never_opened", ()):
        for line in first_unmeasured:
            print(f"<!-- UNMEASURED: {comment_safe(line)} -->")
    if getattr(args, "annotate", False):
        header, n_nodes = annotate_tree(res.tree, rec)
        print(f"<!-- node provenance: {n_nodes} node(s) changed by an overlay; removals: "
              f"{len(rec.removed)} -->")
        for line in header:
            print(f"<!-- {line} -->")
    print(etree.tostring(res.tree, pretty_print=True, encoding="unicode"))
    # rc 3 == DEGRADED, the toolkit contract: a tree was produced, but not over the
    # whole population. Never 0 -- "could not check part of it" is not a pass.
    return 3 if res.skipped else 0


if __name__ == "__main__":
    raise SystemExit(main())
