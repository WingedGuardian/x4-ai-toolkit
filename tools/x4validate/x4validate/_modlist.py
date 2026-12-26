"""x4modlist — mod-registry CLI: ingest the modlist, refresh upstream data, triage.

API-FIRST: all Nexus access is via the API (never scrape). See _nexus.py.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from lxml import etree
from ruamel.yaml.error import YAMLError

from . import _closedpipe, _nexus, _registry
from x4validate import _paths, __version__

NINE_ZERO = date(2026, 6, 10)  # X4 9.00 release
CHURN_DAYS = 14

# RG-3 refinement (user decision 2026-09-26): authors routinely date a manifest BEFORE
# they finish uploading it, so an upstream upload a day or two after the installed
# manifest's date is very often the SAME release, not a new one -- the raw "uploaded
# after" rule (RG-3) flagged those as `available` on every such mod. A window of this
# many days AFTER the manifest date reads as `same-release?` instead of `available`;
# strictly beyond it still reads `available`. The true false-positive rate this trades
# against a false-negative rate (a real update landing inside the window would be missed)
# is UNMEASURED until the next online refresh confirms some of these by hand -- say so
# in the basis text, don't just silently reclassify.
UPDATE_GRACE_DAYS = 3


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def _dash_path(reg_path) -> Path:
    """WORKLIST.md sits next to whichever registry we're using.

    Normalize through `_registry_file` first: when the configured location is a
    DIRECTORY, `.parent` of the raw path is the directory ABOVE it, so the
    dashboard landed beside the registry folder instead of inside it. This is
    the third place that has to know the rule (load, save, and here) — teaching
    only some of them is how a "fixed" path bug half-persists.
    """
    base = reg_path if reg_path else _registry.require(
        _registry.DEFAULT_REGISTRY, "the registry location",
        "set X4_MODS (or X4_REGISTRY), or pass --registry")
    return _registry._registry_file(Path(base)).parent / "WORKLIST.md"


def _classify(meta: "_nexus.ModMeta", today: date, is_custom: bool = False) -> tuple[str, str]:
    """(classification, settled) from API truth only. 9.0-readiness is NOT in the
    API, so post-9.0-update is a *proxy*; pre-9.0 mods are 'predates-9.0/review'.

    removed/hidden means "unavailable to DOWNLOAD from Nexus" — for a mod the user
    is NOT custom-editing that's a real drop (abandoned/pulled). But if the mod is
    marked custom_edited (a locally-maintained fork, e.g. an author who hid their
    page mid-update while we keep porting our own copy), "drop" is actively wrong
    guidance — surface it as its own lane instead."""
    if meta.status in ("removed", "hidden"):
        if is_custom:
            return "custom-local", "n/a — upstream unavailable, local fork maintained"
        return "drop", "unavailable"
    try:
        upd = date.fromisoformat(meta.updated)
    except (ValueError, TypeError):
        return "untriaged", "unknown"
    if upd >= NINE_ZERO:
        if (today - upd).days <= CHURN_DAYS:
            return "churning", "churning"
        return "ready", "stable"
    return "predates-9.0", "unknown"


def _file_as_meta(meta: "_nexus.ModMeta", fmeta: "_nexus.FileMeta") -> "_nexus.ModMeta":
    """The page's status/name with the FILE's version and upload date.

    Classification asks "was this updated after 9.0, and has it settled?" — for an
    add-on shipped as a file, the honest input is the file's own upload date, not
    the page's. The page's `status` still applies (a hidden page means the file is
    not downloadable either), so that is kept.
    """
    return _nexus.ModMeta(meta.nexus_id, meta.name, fmeta.version, fmeta.uploaded,
                          meta.status, meta.author)


def _humanize(content_id: str) -> str:
    """Turn a folder-id into a searchable name: split camelCase + underscores.
    e.g. kuerteeSocialStandingsAndCitizenships -> 'kuertee Social Standings And Citizenships'."""
    s = content_id.replace("_", " ")
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", s)  # camelCase boundary
    return re.sub(r"\s+", " ", s).strip()


def _strip_author_label(name: str) -> str:
    """Manifest names often prefix the real title with an author/category label,
    e.g. 'kuertee: Ship scanner' or 'kuertee UI: Boarding operation notifications'
    -> 'Ship scanner' / 'Boarding operation notifications' (the label usually
    isn't in the Nexus mod title)."""
    if ":" in name:
        prefix, rest = name.split(":", 1)
        if len(prefix.split()) <= 3 and rest.strip():
            return rest.strip()
    return name.strip()


def _manifest_name_variants(name: str) -> list[str]:
    """Progressive fallback variants for a manifest title, most-specific first:
    full name -> drop a ' - <suffix>' qualifier (e.g. 'Vibrant Engine Plumes -
    Divinity Edition' -> 'Vibrant Engine Plumes') -> drop a trailing ALL-CAPS
    qualifier word (e.g. 'Terran Beam Weapons VRO' -> 'Terran Beam Weapons')."""
    variants = [name]
    if " - " in name:
        variants.append(name.split(" - ", 1)[0].strip())
    words = name.split()
    if len(words) > 1 and words[-1].isupper() and 2 <= len(words[-1]) <= 5:
        variants.append(" ".join(words[:-1]))
    return variants


def _search_with_fallback(name_hint: str) -> list[tuple[int, str]]:
    """Search; if empty and multi-word, retry dropping the leading token (often
    an author prefix not present in the Nexus title)."""
    hits = _nexus.search_mods(name_hint, 5)
    if not hits and " " in name_hint:
        hits = _nexus.search_mods(name_hint.split(" ", 1)[1], 5)
    return hits


# Words that carry no identity — they appear in hundreds of X4 mod titles, so two
# names sharing only these are NOT the same mod ("... VRO patch" matches everything).
_GENERIC = {
    "x4", "foundations", "mod", "mods", "modpack", "pack", "patch", "patches",
    "vro", "the", "and", "for", "of", "a", "an", "to", "with", "version", "versions",
    "standard", "compatibility", "compat", "fix", "fixes", "update", "updated",
    "port", "edition", "addon", "add", "on", "new", "reworked", "rebalanced",
    "trimmed", "adaptation", "expansion", "overhaul", "ship", "ships", "extension",
}


def _identity_tokens(name: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (name or "").lower())
            if w not in _GENERIC and len(w) > 2}


def _match_strength(own_name: str, nexus_name: str) -> str:
    """How well could *nexus_name* be the upstream page for *own_name*?

    Returns "strong" | "weak" | "none". The three-way answer is the point: the
    previous boolean version made every plausible hit equally acceptable and the
    caller simply took the first one, so a single shared word decided an identity.
    Measured case: "CPSDO Faction Pack 9.0+" scores a shared token against BOTH
    "Faction Filter for Ships" and "Apus Stellar Treaty - New Faction and Sectors",
    and the real answer is neither — it is a FILE on a different mod's page, which
    no name search can reach. Two weak candidates must produce a question, not a
    winner.

    strong = the whole name matches once punctuation is removed (either direction),
             or the names share a *distinctive* token (>=5 chars, e.g. "cpsdo").
    weak   = they share only short/common identity tokens ("beam", "hud", "war").
    """
    a, b = _identity_tokens(own_name), _identity_tokens(nexus_name)
    squash_a = re.sub(r"[^a-z0-9]", "", (own_name or "").lower())
    squash_b = re.sub(r"[^a-z0-9]", "", (nexus_name or "").lower())
    if squash_a and squash_b and (squash_a in squash_b or squash_b in squash_a):
        return "strong"
    if not a or not b:
        # Nothing to judge on. Formerly this returned True ("don't invent a
        # rejection") and the hit was then taken as the answer — an absence of
        # evidence spent as evidence. It is weak: keep it as a candidate, never
        # as a verdict.
        return "weak"
    shared = a & b
    if not shared:
        return "none"
    return "strong" if any(len(t) >= 5 for t in shared) else "weak"


def _plausible_match(own_name: str, nexus_name: str) -> bool:
    """Back-compat shim: is this hit worth keeping as a candidate at all?"""
    return _match_strength(own_name, nexus_name) != "none"


def _resolve_identity(content_id: str, auto) -> tuple[int | None, str]:
    """A3 cascade (API-first) -> (nexus_id | None, id_state).

    ws_ -> Steam title -> Nexus search; named -> prefer the mod's OWN manifest name
    (`installed_name`, straight from its content.xml — far more reliable than
    guessing from the folder/content id) -> else a humanized-id guess -> Nexus
    search, with an author-prefix-drop retry. Never scrapes Nexus.

    Returns a STATE alongside the id, and returns no id at all when the evidence
    does not single one out. Guessing is fine; guessing silently is not.
    """
    if content_id.startswith("ws_"):
        name_hint = content_id
        t = _nexus.steam_title(content_id)
        if t:
            name_hint = t[0]
            auto["steam_title"] = t[0]
        candidates = [name_hint]
    else:
        installed_name = auto.get("installed_name")
        candidates = (_manifest_name_variants(_strip_author_label(installed_name))
                     if installed_name else []) + [_humanize(content_id)]

    hits, used_hint = [], None
    # A failed search raises: it says nothing about this mod, so there is no state to return.
    for hint in candidates:
        hits = _search_with_fallback(hint)
        if hits:
            used_hint = hint
            break
    if not hits:
        return None, "unmatched"

    auto["resolve_hint"] = used_hint
    # Keep top candidates so the user can spot-check / correct cheaply.
    auto["candidates"] = [f"{mid}:{nm}" for mid, nm in hits[:3]]
    own_name = auto.get("installed_name") or _humanize(content_id)

    scored = [(h, _match_strength(own_name, h[1])) for h in hits]
    strong = [h for h, s in scored if s == "strong"]
    weak = [h for h, s in scored if s == "weak"]

    if len(strong) == 1:
        auto["resolve"] = "auto (strong match)"
        return strong[0][0], "exact"
    if len(strong) > 1:
        # Several names each look like this mod. Picking one is a coin flip dressed
        # as an answer, so record the question instead and store NO id.
        auto["resolve"] = f"ambiguous ({len(strong)} strong matches)"
        return None, "ambiguous"
    if len(weak) == 1:
        auto["resolve"] = "auto (weak match — spot-check)"
        return weak[0][0], "guess"
    if len(weak) > 1:
        auto["resolve"] = f"ambiguous ({len(weak)} weak matches)"
        return None, "ambiguous"
    # Every hit is unrelated. Leaving it UNRESOLVED is strictly better than a
    # confident wrong id: a wrong id makes update-detection track someone else's
    # mod while the row reads 'settled: stable'. Measured 2026-07-26: 7 of 69
    # resolved mods were wrong this way, e.g. cpsdo_vro ("CPSDO VRO Adaptation
    # Pack") -> 2017 "Firefly (Serenity) VRO and standard versions", because the
    # search for 'cpsdo vro' returns nothing while 'cpsdo' returns five correct
    # hits, and the top result was taken on faith.
    auto["resolve"] = "unmatched (needs review)"
    return None, "unmatched"


#: The toolkit's shared shell environment, which holds THE ONE Steam-manifest reader
#: (`x4_acf_buildid`; tests/test_acf_buildid_has_one_parser.py). Python asks it rather than
#: parse the .acf a second way: a manifest carries one "buildid" per beta branch too.
_X4_ENV_SH = Path(__file__).resolve().parents[3] / ".claude" / "hooks" / "_x4-env.sh"


def installed_build() -> tuple[str | None, str]:
    """MEASURE the installed game build: (build id, where it came from) or (None, why not).

    Runs `x4_acf_buildid "$X4_APPMANIFEST"` in the toolkit's shell environment, which resolves the
    manifest from the same config the guards read (X4_APPMANIFEST, else derived from X4_GAME)."""
    import subprocess
    from x4validate._freshcli import find_bash
    if not _X4_ENV_SH.is_file():
        return None, f"the shell helper {_X4_ENV_SH} is missing"
    bash = find_bash()
    if not bash:
        return None, "no bash found to run x4_acf_buildid (set X4_BASH)"
    # env-ok: an env dict handed to the shell helper, which resolves the config layers itself
    env = dict(os.environ)
    # HOOK_DIR: the helper derives the toolkit root from it exactly as a hook does, so a
    # config's own X4_TOOLKIT still wins (an exported X4_TOOLKIT would override it).
    env.setdefault("HOOK_DIR", _X4_ENV_SH.parent.as_posix())
    script = ('source "$1" >/dev/null 2>&1; '
              '[ -n "${X4_APPMANIFEST:-}" ] || { echo "NOMANIFEST"; exit 3; }; '
              'printf "%s\\n" "$X4_APPMANIFEST"; x4_acf_buildid "$X4_APPMANIFEST"')
    try:
        r = subprocess.run([bash, "-c", script, "_", _X4_ENV_SH.as_posix()], env=env,
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"running x4_acf_buildid failed: {e}"
    lines = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
    if r.returncode == 3:
        return None, ("no Steam app manifest configured (set X4_APPMANIFEST, or an X4_GAME "
                      "inside a Steam library)")
    if r.returncode != 0 or len(lines) < 2 or not lines[-1].isdigit():
        where = lines[0] if lines else "the configured manifest"
        return None, f"no installed buildid could be read from {where}"
    return lines[-1], f"read from {lines[0]}"


def cmd_ingest(args) -> int:
    """Two passes: (1) the profile content.xml — SECONDARY, just backfills a
    registry row for any historically-tracked id so nothing is silently dropped;
    (2) the installed-folder scan — PRIMARY, authoritative for installed/enabled/
    version/name/author. Pass 2 always runs last so it wins."""
    reg_path = Path(args.registry) if args.registry else _registry.require(
        _registry.DEFAULT_REGISTRY, "the registry location",
        "set X4_MODS (or X4_REGISTRY), or pass --registry")
    reg = _registry.load_registry(reg_path)

    added = existing = 0
    if not args.installed_only:
        content = Path(args.content) if args.content else _registry.PROFILE_CONTENT
        if content is None:
            # SECONDARY source only — skipping it is fine, skipping it SILENTLY
            # is not (it looks like the cross-check ran and found nothing).
            print("note: profile content.xml not configured (X4_PROFILE) — "
                  "SECONDARY cross-check skipped", file=sys.stderr)
        else:
            try:
                ids = _registry.ingest_content_xml(content)
            except (OSError, etree.XMLSyntaxError) as exc:
                # XMLSyntaxError is NOT an OSError: a malformed profile used to crash
                # ingest with a traceback instead of this refusal (AUDIT-2026-09-24 RG-4).
                print(f"error: cannot read profile content.xml: {exc}", file=sys.stderr)
                print("       (pass --content, or --installed-only to skip the "
                      "cross-check)", file=sys.stderr)
                return 2
            added, existing = _registry.merge(reg, ids, enabled_only=not args.all)

    dirs = [Path(d) for d in args.dirs.split(",")] if args.dirs else None
    if dirs:
        # scan_installed skips a non-directory, so a typo'd --dirs scans nothing
        # and the run reports "0 installed" — which reads as "you have no mods".
        missing = [str(d) for d in dirs if not d.is_dir()]
        if missing:
            print(f"error: --dirs entries are not directories: {', '.join(missing)}",
                  file=sys.stderr)
            print("       (refusing to report an installed-mod count for a path that "
                  "was never scanned)", file=sys.stderr)
            return 2
    else:
        roots = _registry.default_installed_dirs()
        if not roots:
            print("error: no installed-mod roots configured — the PRIMARY scan has "
                  "nowhere to look", file=sys.stderr)
            print("       set X4_GAME (or X4_EXTENSIONS) for the game-root "
                  "extensions\\ folder, or pass --dirs", file=sys.stderr)
            print("       (run `x4validate --paths` to see what resolved)",
                  file=sys.stderr)
            return 2
        existing_roots = [d for d in roots if d.is_dir()]
        if not existing_roots:
            print("error: none of the configured installed-mod roots exist:",
                  file=sys.stderr)
            for d in roots:
                print(f"       {d}", file=sys.stderr)
            print("       (refusing to report an installed-mod count for paths that "
                  "were never scanned)", file=sys.stderr)
            return 2
        print("scanning roots: " + ", ".join(str(d) for d in roots))
    dropped: list[str] = []
    # INSTALLED: the registry's job is to inventory what is ON DISK. A disabled
    # mod is still installed, still needs triage, and is exactly what the
    # "did I forget to re-acquire something?" cross-check is looking for.
    installed = _registry.mods("installed", dirs, dropped)
    for d in dropped:
        # Excluding the mod is right — X4 needs a readable content.xml too — but
        # it must not shrink the registry's world model in silence.
        print(f"warning: NOT INGESTED — {d}", file=sys.stderr)
    unread = {d.partition(": content.xml ")[0] for d in dropped if ": content.xml " in d}
    kept = [m["id"] for m in reg["mods"] if m["auto"].get("installed") and m["auto"].get("folder") in unread]
    if kept:
        print(f"         still recorded as installed, from an earlier scan: {', '.join(kept)}", file=sys.stderr)
    new, matched, not_installed = _registry.merge_installed(reg, installed, unread)

    # The build is a MEASUREMENT or it is UNKNOWN: --build, else the installed Steam manifest.
    # Never the previous registry value -- it may predate a game update (F123) -- but a value
    # about to be erased is named, so losing it is never silent (2026-12-09: a bare ingest
    # blanked a measured 27093066 without a word).
    if args.build:
        build, how = args.build, "given with --build"
    else:
        build, how = installed_build()
    if build:
        print(f"game build: {build} ({how})")
    else:
        old = reg["meta"].get("game_build")
        print(f"warning: game build UNKNOWN: {how}", file=sys.stderr)
        if old:
            print(f"         the registry's previous build {old} is NOT kept (it may predate a "
                  f"game update); pass --build <id> to record one", file=sys.stderr)
    reg["meta"]["game_build"] = build
    reg["meta"]["generated"] = _now()
    _registry.save_registry(reg, reg_path)
    dash = _registry.write_dashboard(reg, _dash_path(reg_path))
    print(f"profile content.xml (cross-check): +{added} new, {existing} existing")
    print(f"installed folders (PRIMARY, {len(installed)} found): "
          f"+{new} new to registry, {matched} matched prior research, "
          f"{not_installed} tracked-but-not-installed")
    print(f"registry:  {reg_path}")
    print(f"dashboard: {dash}")
    return 0


def _parse_date(value) -> date | None:
    """A calendar date from a manifest or API date string, or None when it cannot say.

    MEASURED 2026-09-25 over 156 installed manifests: 123 `YYYY-MM-DD`, 1 `YYYY-MM-D`,
    1 `25 December 2024`, 31 with no `date` at all. Those shapes parse; anything else is
    None -- an unknown, never a guessed date.
    """
    if not value:
        return None
    text = str(value).strip()
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    try:
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return datetime.strptime(text, "%d %B %Y").date()
    except ValueError:
        # silent-ok: None IS the channel -- the caller renders it as an `unknown`
        # update verdict naming the missing date, never as "no update".
        return None


def _upstream_newest(nid: int, fmeta) -> tuple[str | None, str]:
    """(upload date, what it is) of the upstream file an update is judged against.

    The newest MAIN file on the page (user decision 2026-09-25, AUDIT-2026-09-24 RG-3).
    A row pinned to a FILE (`resolve --file`) is judged against that file's newest
    SUCCESSOR instead: an add-on on someone else's page does not update when the page
    owner uploads, but it does when its own file is superseded. The chain is the page's
    `file_updates` (old -> new file id), followed to its end; a successor not listed on
    the page ends the walk at the last listed one; no chain means the pinned file itself.
    """
    if fmeta is not None:
        files, updates = _nexus.fetch_file_listing(nid)
        by_id = {f.file_id: f for f in files}
        cur, seen = fmeta, {fmeta.file_id}
        while updates.get(cur.file_id) in by_id and updates[cur.file_id] not in seen:
            cur = by_id[updates[cur.file_id]]
            seen.add(cur.file_id)
        how = ("pinned" if cur.file_id == fmeta.file_id
               else f"successor of pinned file {fmeta.file_id}:")
        return cur.uploaded or None, f"{how} file {cur.file_id} {cur.name!r} v{cur.version}"
    files = _nexus.fetch_files(nid)
    mains = [f for f in files if (f.category or "").upper() == "MAIN" and f.uploaded]
    if not mains:
        return None, f"no MAIN file with an upload date among {len(files)} on the page"
    newest = max(mains, key=lambda f: f.uploaded)
    return newest.uploaded, f"MAIN file {newest.file_id} {newest.name!r} v{newest.version}"


def _update_verdict(installed_date, upstream_date, trusted: bool) -> tuple[str, str]:
    """("available" | "same-release?" | "none" | "unknown" | "unconfirmed", the basis,
    both dates printed).

    "Has an update" means the upstream file was UPLOADED more than `UPDATE_GRACE_DAYS`
    days AFTER the installed copy's manifest date. Version strings are not compared: 77
    registry rows carried an upstream version and 1 matched its installed one as a
    string, across 6 upstream version shapes against integer manifest versions -- not
    comparable (RG-3).

    An upload within the grace window (0..UPDATE_GRACE_DAYS days after the manifest
    date) reads `same-release?` instead: authors commonly date the manifest before they
    finish uploading it, so a gap that small is very often the same release landing,
    not a new one (RG-3 refinement, user decision 2026-09-26). Strictly BEFORE or equal
    to the manifest date is still `none` -- the window only widens the grace given to an
    upload that came AFTER.
    """
    basis = (f"upstream uploaded {upstream_date or '?'} vs installed manifest dated "
             f"{installed_date or '?'}")
    if not trusted:
        return "unconfirmed", basis + " -- the identity is a guess, so the upstream may be another mod"
    i, u = _parse_date(installed_date), _parse_date(upstream_date)
    if i is None or u is None:
        missing = ("the installed manifest has no usable date" if i is None
                   else "no upstream upload date")
        return "unknown", f"{basis} -- {missing}"
    delta = (u - i).days
    if delta <= 0:
        return "none", basis
    if delta <= UPDATE_GRACE_DAYS:
        return "same-release?", (f"{basis} -- likely the same release: uploaded within "
                                  f"{UPDATE_GRACE_DAYS} days of the manifest date")
    return "available", basis


_UPDATE_FIELDS = ("update", "update_basis", "upstream_newest", "upstream_newest_uploaded")


def _clear_update(a) -> None:
    """Drop an update verdict that no longer describes this row.

    A verdict belongs to the fetch that produced it. A row that now ends in `error`,
    `untriaged` or `off-nexus`, or whose identity was re-pinned, has no fetch backing it,
    and a stale `available` there read as a current finding (review of RG-3).
    """
    for k in _UPDATE_FIELDS:
        a.pop(k, None)


def _record_update(a, nid: int, fmeta, state: str):
    """Store the update verdict on row *a*. Returns a NexusFatal to stop on, else None."""
    fatal = None
    try:
        up, what = _upstream_newest(nid, fmeta)
    except _nexus.NexusFatal as exc:
        up, what, fatal = None, f"file list not fetched ({exc})", exc
    except _nexus.NexusError as exc:
        up, what = None, f"file list not fetched ({exc})"
    verdict, basis = _update_verdict(a.get("installed_date"), up,
                                     state in _registry.TRUSTED_ID_STATES)
    a["update"], a["update_basis"] = verdict, basis
    a["upstream_newest"], a["upstream_newest_uploaded"] = what, up
    return fatal


def cmd_refresh(args) -> int:
    """Fetch upstream metadata for the registry's mods, one row at a time.

    Three properties, each the fix for a way a refresh used to LOSE work (AUDIT-2026-09-24):

    * RG-4: a --registry path that is not a file is REFUSED. `load_registry` returns an
      empty registry for a missing file, so a typo used to write a NEW, empty registry
      there and report success.
    * RG-1: the registry is saved even when the run ends early, so every row fetched
      before a failure is kept. It used to be saved once, at the end, and one network
      drop lost the whole run.
    * RG-2: a failure that applies to the whole run -- no/invalid key, rate limit spent,
      network down (`_nexus.NexusFatal`) -- STOPS it, leaves the rows it had not fetched
      exactly as they were, and exits 2. It used to be recorded per row as `error`, which
      overwrote every lane and kept calling the API with a key it knew was refused.
    """
    reg_path = _registry_path(args)
    reg = _registry.load_registry(reg_path)
    today = datetime.now(timezone.utc).date()
    _nexus.reset_rate_limit()
    want = {i.strip() for i in args.ids.split(",") if i.strip()} if args.ids else None
    if want is not None and not want:
        print("error: --ids names no mod. Nothing was refreshed.", file=sys.stderr)
        return 2
    unknown = sorted(want - {m["id"] for m in reg["mods"]}) if want else []
    if unknown:
        print(f"error: not in the registry: {', '.join(map(repr, unknown))}. Nothing was refreshed.",
              file=sys.stderr)
        return 2

    if want:
        # Explicit --ids targets a mod regardless of installed status (e.g. to
        # check an old-modlist mod's upstream status before re-acquiring it).
        mods = [m for m in reg["mods"] if m["id"] in want]
    else:
        mods = [m for m in reg["mods"] if m["auto"].get("installed")]
    if args.seeded:
        mods = [m for m in mods if m["auto"].get("nexus_id")]
    if args.limit:
        mods = mods[: args.limit]

    if getattr(args, "dry_run", False):
        return _print_refresh_plan(mods, args, today)

    already = sum(_refresh_plan_row(m, args, today) == "skip-today" for m in mods)
    resolved = fetched = errors = skipped = 0
    fatal: _nexus.NexusFatal | None = None
    checked: set[str] = set()     # rows whose update verdict was produced THIS run
    try:
        fatal, resolved, fetched, errors, skipped = _refresh_rows(
            mods, args, today, checked)
    finally:
        # Saved on EVERY exit, including an exception nobody anticipated: the rows
        # fetched so far are real data and must not depend on the run finishing.
        _registry.save_registry(reg, reg_path)
        dash = _registry.write_dashboard(reg, _dash_path(reg_path))
    unconfirmed = len(_registry.needs_review(reg))
    print(f"refresh: {fetched} fetched, {resolved} newly id-resolved, {errors} errors, "
          f"{skipped} off-nexus (not searched) ({len(mods)} processed)")
    if already:
        print(f"         {already} row(s) skipped: already checked today (--force includes them)")
    if unconfirmed:
        # Never let a refresh read as "everything is up to date" while a chunk of
        # what it just fetched was fetched against a guessed identity.
        print(f"         {unconfirmed} active mod(s) still have an UNCONFIRMED identity — "
              f"their upstream data may describe a different mod. Run `x4modlist verify`.")
    _print_updates(mods, checked)
    print(f"dashboard: {dash}")
    if fatal is not None:
        print(f"refresh STOPPED: {fatal}", file=sys.stderr)
        print("         every row not yet fetched was left exactly as it was; what was "
              "fetched before the stop is saved. Re-run once the cause is fixed "
              "(rows already checked today are skipped).", file=sys.stderr)
        return 2
    return 0


def _refresh_plan_row(m, args, today) -> str:
    """What `_refresh_rows` would do with this row, by the same tests in the same order, touching nothing."""
    if m["auto"].get("checked_at") == today.isoformat() and not args.force:
        return "skip-today"
    nid, _fid, state = _registry.identity(m)
    if state in _registry.TERMINAL_ID_STATES and not nid:
        return "off-nexus"
    if not nid:
        return "no-id" if args.no_resolve else "resolve"
    return "fetch"


def _print_refresh_plan(mods, args, today) -> int:
    """`refresh --dry-run`: no network, no registry write, no dashboard, so it needs no key."""
    plan: dict[str, list] = {}
    for m in mods:
        plan.setdefault(_refresh_plan_row(m, args, today), []).append(m["id"])
    print(f"refresh --dry-run: {len(mods)} rows in scope. Nothing was fetched or written.")
    for key, what in (("fetch", "have an id: would be fetched"),
                      ("resolve", "have no id: would search for one, then fetch any it finds"),
                      ("no-id", "have no id and --no-resolve is on: would be marked untriaged, no call"),
                      ("off-nexus", "are marked off-nexus: no call"),
                      ("skip-today", "were checked today: skipped, --force includes them")):
        ids = plan.get(key, [])
        print(f"  {len(ids):4} {what}")
        if ids and key in ("fetch", "resolve"):
            print(f"       {', '.join(sorted(ids))}")
    return 0


def _print_updates(mods, checked: set[str]) -> None:
    """The update verdicts over the rows in scope, both dates on every line.

    A verdict this run did NOT produce (the row was skipped by the once-per-day TTL) is
    counted and labelled CARRIED OVER with the date it was checked, never printed as
    though it had just been checked (review of RG-3).
    """
    verdicts: dict[str, list] = {}
    for m in mods:
        v = m["auto"].get("update")
        if v:
            verdicts.setdefault(v, []).append(m)
    if not verdicts:
        return
    counts = ", ".join(f"{len(verdicts[k])} {k}" for k in
                       ("available", "same-release?", "none", "unknown", "unconfirmed")
                       if k in verdicts)
    carried = sum(1 for ms in verdicts.values() for m in ms if m["id"] not in checked)
    print(f"updates: {counts}  (available = the upstream file was uploaded more than "
          f"{UPDATE_GRACE_DAYS} days after the installed manifest's date; same-release? = "
          f"uploaded within {UPDATE_GRACE_DAYS} days of it, likely the same release, NOT "
          f"counted as available; versions are NOT compared)"
          + (f"; {carried} carried over from an earlier check, not re-checked now"
             if carried else ""))
    for m in sorted(verdicts.get("available", []), key=lambda x: x["id"]):
        a = m["auto"]
        tag = ("UPDATE " if m["id"] in checked
               else f"UPDATE (carried over, checked {a.get('checked_at') or '?'})")
        print(f"   {tag} {m['id']:40} {a.get('update_basis')}  [{a.get('upstream_newest')}]")
    for m in sorted(verdicts.get("same-release?", []), key=lambda x: x["id"]):
        a = m["auto"]
        tag = ("SAME-RELEASE? " if m["id"] in checked
               else f"SAME-RELEASE? (carried over, checked {a.get('checked_at') or '?'})")
        print(f"   {tag} {m['id']:40} {a.get('update_basis')}  [{a.get('upstream_newest')}]")


def _refresh_rows(mods, args, today, checked: set[str]) -> tuple:
    """The per-row loop of `cmd_refresh`. Returns (fatal, resolved, fetched, errors, skipped)."""
    resolved = fetched = errors = skipped = 0
    for m in mods:
        a = m["auto"]
        if a.get("checked_at") == today.isoformat() and not args.force:
            continue  # already refreshed today (TTL)

        nid, fid, state = _registry.identity(m)
        if state in _registry.TERMINAL_ID_STATES and not nid:
            # off-nexus: a human already answered "there is no page". Searching
            # again would burn an API call to re-derive a wrong guess they have
            # already overruled once.
            a["classification"] = "off-nexus"
            a["settled"] = "n/a — not distributed on Nexus"
            _clear_update(a)
            skipped += 1
            continue
        if not nid and not args.no_resolve:
            try:
                nid, state = _resolve_identity(m["id"], a)
            except _nexus.NexusFatal as exc:
                return exc, resolved, fetched, errors, skipped
            except (_nexus.NexusError, _nexus.SteamUnavailable) as exc:
                # A failed lookup is not a fact about this mod: overwriting
                # id_state/resolve with "unmatched" would read as a real identity
                # verdict. Leave the existing row exactly as it was, just report the
                # outage (and count it, so it is not indistinguishable from "clean").
                a["error"] = str(exc)
                errors += 1
                continue
            a.pop("error", None)   # the lookup worked this time
            a["id_state"] = state
            if nid:
                a["nexus_id"] = nid
                resolved += 1
        if not nid:
            # `ambiguous` and `unmatched` are real answers and must not be flattened
            # into the same bucket as "never looked" — that is what made 31 rows
            # indistinguishable from each other.
            a["classification"] = "untriaged"
            a["settled"] = f"identity {state}"
            _clear_update(a)
            continue

        try:
            meta = _nexus.fetch_mod(nid)
            fmeta = _nexus.fetch_file(nid, fid) if fid else None
        except _nexus.NexusFatal as exc:
            # Not a fact about THIS mod: leave its row untouched and stop (RG-2).
            return exc, resolved, fetched, errors, skipped
        except _nexus.NexusError as exc:
            a["classification"] = "error"
            a["error"] = str(exc)
            _clear_update(a)
            errors += 1
            continue
        a.pop("error", None)   # a stale error from an earlier run no longer applies

        a["name"], a["author"] = meta.name, meta.author
        a["status"] = meta.status
        if fmeta is not None:
            # This mod ships as a FILE on someone else's page: the page's version
            # tracks whatever its owner last uploaded, which is a different mod's
            # release cadence. Report the FILE, and say which one, or the row
            # answers a question nobody asked.
            a["version"], a["updated"] = fmeta.version, fmeta.uploaded
            a["upstream_file"] = f"{fmeta.file_id}:{fmeta.name} [{fmeta.category}]"
        else:
            a["version"], a["updated"] = meta.version, meta.updated
            a.pop("upstream_file", None)
        a["upstream_from"] = "exact" if state in _registry.TRUSTED_ID_STATES else state

        cls, settled = _classify(meta if fmeta is None else _file_as_meta(meta, fmeta),
                                 today, m["human"].get("custom_edited", False))
        a["classification"], a["settled"] = _registry.cap_classification(state, cls, settled)
        fetched += 1
        # After the row is recorded, so a stop here keeps what was already fetched.
        fatal = _record_update(a, nid, fmeta, state)
        checked.add(m["id"])
        if fatal is not None:
            # NOT stamped checked: the row is incomplete (no update verdict), and the
            # once-per-day TTL would make the re-run this stop recommends skip it until
            # tomorrow (review item 1). The fetched metadata above is still kept.
            return fatal, resolved, fetched, errors, skipped
        a["checked_at"] = today.isoformat()
    return None, resolved, fetched, errors, skipped


def cmd_dashboard(args) -> int:
    reg_path = _registry_path(args)
    reg = _registry.load_registry(reg_path)
    dash = _registry.write_dashboard(reg, _dash_path(reg_path))
    print(f"dashboard regenerated: {dash}")
    return 0


def _registry_path(args) -> Path:
    """The registry file these args address, and refuse a path that isn't one.

    `load_registry` falls back to a fresh EMPTY registry for a missing file, so a
    typo'd --registry made every later "not in registry: <id>" a lie about the
    mod rather than about the path.
    """
    if not getattr(args, "registry", None):
        # Not configured is NOT the same as not created yet. This used to warn and
        # continue with a CWD-relative guess, so an empty registry made every count
        # downstream read "0 mods" — a statement about your modlist rather than
        # about the missing setting. Unconfigured now refuses with the setting
        # named (a first run before `ingest` with the location CONFIGURED still
        # proceeds on the legitimately-not-yet-created file).
        return _registry.require(_registry.DEFAULT_REGISTRY, "the registry location",
                                 "set X4_MODS (or X4_REGISTRY), or pass --registry")
    path = _registry._registry_file(Path(args.registry))
    if not path.is_file():
        print(f"error: --registry is not a file: {path}", file=sys.stderr)
        print("       (an empty registry would make every id below look untracked)",
              file=sys.stderr)
        raise SystemExit(2)
    return path


def _refuse_empty(reg, reg_path) -> bool:
    """True, with the reason on stderr, when the registry has no active mod to answer about.

    "Nothing needs review" is a statement about mods that were looked at."""
    if any(_registry._active(m) for m in reg["mods"]):
        return False
    print(f"error: no active mods in the registry ({reg_path}), so there was nothing to check",
          file=sys.stderr)
    print("       (run `x4modlist ingest` to scan the installed mods)", file=sys.stderr)
    return True


def _find(reg, content_id):
    for m in reg["mods"]:
        if m["id"] == content_id:
            return m
    return None


def cmd_needs_review(args) -> int:
    reg_path = _registry_path(args)
    reg = _registry.load_registry(reg_path)
    if _refuse_empty(reg, reg_path):
        return 2
    review = _registry.needs_review(reg)
    if not review:
        print("nothing needs spot-check")
        return 0
    print(f"{len(review)} need spot-check (resolve <id> <nexus_id> | ignore <id>):")
    for m in sorted(review, key=lambda x: x["id"]):
        a = m["auto"]
        cur = f"{a.get('nexus_id')}:{a.get('name')}" if a.get("nexus_id") else "unresolved"
        cands = " | ".join(a.get("candidates") or [])
        print(f"  {m['id']:42} -> {cur}" + (f"   candidates: {cands}" if cands else ""))
    return 0


def cmd_resolve(args) -> int:
    """Pin an identity. The pin goes in `human:` so it is PERMANENT.

    Previously this wrote `auto.nexus_id` + `resolve: manual`, i.e. a human verdict
    stored in the tool-owned half of the row. Nothing overwrote it in practice, but
    nothing guaranteed not to either, and it left no way to say the two things a
    human most often knows: "this ships as a FILE on that page" and "this has no
    page at all".
    """
    reg_path = _registry_path(args)
    reg = _registry.load_registry(reg_path)
    m = _find(reg, args.id)
    if m is None:
        print(f"not in registry: {args.id}", file=sys.stderr)
        return 2
    a, h = m["auto"], m["human"]
    today = datetime.now(timezone.utc).date()

    if str(args.nexus_id).strip().lower() == "none":
        h["nexus_id"] = "none"
        h["nexus_file_id"] = None
        h["verified_on"] = today.isoformat()
        a["classification"], a["settled"] = "off-nexus", "n/a — not distributed on Nexus"
        a.pop("candidates", None)
        _clear_update(a)
        _registry.save_registry(reg, reg_path)
        _registry.write_dashboard(reg, _dash_path(reg_path))
        print(f"{args.id}: recorded as NOT on Nexus — it will not be searched again")
        return 0

    try:
        nexus_id = int(args.nexus_id)
    except (TypeError, ValueError):
        print(f"error: nexus_id must be an integer or 'none', got {args.nexus_id!r}",
              file=sys.stderr)
        return 2

    h["nexus_id"] = nexus_id
    file_arg = getattr(args, "file", None)
    h["nexus_file_id"] = int(file_arg) if file_arg else None
    h["verified_on"] = today.isoformat()
    a["nexus_id"] = nexus_id            # mirrored for readability; human: is authoritative
    a["nexus_file_id"] = h["nexus_file_id"]
    a["id_state"] = "pinned"
    a["resolve"] = "manual"
    a.pop("candidates", None)
    _clear_update(a)        # judged against the OLD id; the next refresh recomputes it,
    a["checked_at"] = None  # and would skip a row that reads as checked today

    try:
        meta = _nexus.fetch_mod(nexus_id)
        fmeta = _nexus.fetch_file(nexus_id, h["nexus_file_id"]) if h["nexus_file_id"] else None
    except _nexus.NexusError as exc:
        # The PIN still stands — it is a human statement of fact and does not depend
        # on the network. Only the fetched-metadata half failed, and saying so is the
        # difference between "your correction was lost" and "we could not look it up".
        _registry.save_registry(reg, reg_path)
        _registry.write_dashboard(reg, _dash_path(reg_path))
        print(f"pinned {args.id} -> {nexus_id}"
              + (f" file {h['nexus_file_id']}" if h["nexus_file_id"] else "")
              + f"; upstream fetch failed: {exc}", file=sys.stderr)
        return 1

    a["name"], a["author"], a["status"] = meta.name, meta.author, meta.status
    if fmeta is not None:
        a["version"], a["updated"] = fmeta.version, fmeta.uploaded
        a["upstream_file"] = f"{fmeta.file_id}:{fmeta.name} [{fmeta.category}]"
    else:
        a["version"], a["updated"] = meta.version, meta.updated
        a.pop("upstream_file", None)
    a["upstream_from"] = "exact"
    a["classification"], a["settled"] = _classify(
        meta if fmeta is None else _file_as_meta(meta, fmeta), today,
        m["human"].get("custom_edited", False))
    _registry.save_registry(reg, reg_path)
    _registry.write_dashboard(reg, _dash_path(reg_path))
    detail = f" file {fmeta.file_id} ({fmeta.name!r} v{fmeta.version})" if fmeta else ""
    print(f"pinned {args.id} -> {nexus_id} {meta.name!r}{detail} [{a['classification']}]")
    return 0


def cmd_source(args) -> int:
    """Record where a mod actually comes from when it is not a Nexus page.

    31 of the installed rows had no id and sat as `untriaged` forever, re-searched
    on every refresh — Workshop items, bundled add-ons, and the user's own local
    mods, none of which a Nexus name search can ever resolve. `untriaged` implied
    unfinished work; this states the finished answer.
    """
    reg_path = _registry_path(args)
    reg = _registry.load_registry(reg_path)
    m = _find(reg, args.id)
    if m is None:
        print(f"not in registry: {args.id}", file=sys.stderr)
        return 2
    h, a = m["human"], m["auto"]
    h["source"] = args.source
    h["verified_on"] = datetime.now(timezone.utc).date().isoformat()
    a["classification"], a["settled"] = "off-nexus", f"tracked via {args.source}"
    a.pop("candidates", None)
    _clear_update(a)
    _registry.save_registry(reg, reg_path)
    _registry.write_dashboard(reg, _dash_path(reg_path))
    print(f"{args.id}: source = {args.source} (no longer searched on Nexus)")
    return 0


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _rescore(reg) -> tuple[int, int]:
    """Promote guess -> exact ONLY where the two names are literally the same string.

    Deliberately far stricter than `_match_strength`'s "strong". Containment is not
    enough here and the difference is not academic: the stored id for `Ventures` is
    "Savegame for Ventures", which shares a long distinctive token and *contains*
    the name, and is a different mod. Equality modulo punctuation/case is the only
    evidence cheap enough to act on offline without re-introducing the laundering
    this whole change exists to stop.

    Returns (promoted, left_alone). Never downgrades a pin, never touches an id.
    """
    promoted = left = 0
    for m in reg["mods"]:
        a = m["auto"]
        _, _, state = _registry.identity(m)
        if state != "guess" or not a.get("nexus_id"):
            continue
        own, upstream = a.get("installed_name") or "", a.get("name") or ""
        if own and upstream and _squash(own) == _squash(upstream):
            a["id_state"] = "exact"
            a["resolve"] = "rescored (manifest name == upstream title)"
            _reclassify_offline(m)
            promoted += 1
        else:
            left += 1
    return promoted, left


def _reclassify_offline(m) -> None:
    """Re-derive a row's lane from the upstream data it ALREADY holds, after its id_state
    changed. No API call.

    AUDIT-2026-09-24 RG-4: `verify --rescore` promoted a guess to `exact` but left the lane
    that `cap_classification` had held at needs-confirmation, and a same-day refresh
    skips the row (once-per-day TTL), so the promoted row stayed capped until tomorrow.
    The lane is a function of (id_state, upstream data); when one changes, recompute it.
    A row never fetched has no upstream data to classify and is left alone.
    """
    a = m["auto"]
    if not a.get("checked_at"):
        return
    meta = _nexus.ModMeta(int(a.get("nexus_id") or 0), a.get("name") or "",
                          str(a.get("version") or ""), str(a.get("updated") or ""),
                          a.get("status") or "", a.get("author") or "")
    _, _, state = _registry.identity(m)
    cls, settled = _classify(meta, datetime.now(timezone.utc).date(),
                             m["human"].get("custom_edited", False))
    a["classification"], a["settled"] = _registry.cap_classification(state, cls, settled)
    a["upstream_from"] = "exact" if state in _registry.TRUSTED_ID_STATES else state


def cmd_tracked(args) -> int:
    """What the ACCOUNT tracks on Nexus, set against what is INSTALLED here.

    Tracking is a THIRD population, distinct from the two `_registry` already
    models (`installed` = on disk, `active` = engine-loadable). It is what the
    user asked Nexus to watch, and the interesting rows are the two mismatches:

      followed, not installed  -- candidates the user already showed interest in
      installed, not followed  -- updates NOBODY WILL HEAR ABOUT, which is the
                                  one that costs something silently

    The account-wide denominator is printed first and always. MEASURED: the
    endpoint returned 1,616 rows across 9 games for 413 x4foundations ones, so a
    bare "413 tracked" would hide three quarters of the payload.
    """
    reg_path = _registry_path(args) if args.registry else None   # refuse a typo before the network call
    try:
        t = _nexus.fetch_tracked(args.domain)
    except _nexus.NexusError as exc:
        # Uncaught, this crashed the whole command on any Nexus outage or auth
        # failure. `str(exc)` never carries the key itself (only "check
        # X4_NEXUS_KEY", the env var NAME) -- same guarantee every other Nexus
        # catch in this module relies on.
        print(f"x4modlist: could not fetch the tracked list ({exc})", file=sys.stderr)
        return 2
    # The parts must SUM TO THE DENOMINATOR, and they did not: `others` was
    # `total - kept`, but `kept` counts UNIQUE IDS while `total` counts ROWS, so
    # every duplicate row of THIS domain was reported as belonging to another
    # game. MEASURED on the suite's pre-existing fixture in
    # test_fetch_tracked_filters_to_the_domain_AND_reports_the_denominator: 5 rows,
    # 3 of them x4foundations (one a duplicate of another), 1 skyrim, 1 starfield.
    # total 5 - kept 2 = 3, rendered as "3 belong to other games" when 2 do.
    mine = t.domains.get(args.domain, 0)
    others = sum(n for d, n in t.domains.items() if d != args.domain)
    print(f"tracked on Nexus: {t.kept} for {args.domain}, from {t.total} row(s) "
          f"across {len(t.domains)} game(s) — {mine} row(s) for {args.domain}, "
          f"{others} for other games")
    if t.malformed:
        print(f"  ⚠ {t.malformed} row(s) dropped: no usable mod_id (counted, not skipped)")
    if t.no_domain:
        print(f"  ⚠ {t.no_domain} row(s) name NO game at all — neither this domain nor "
              "another. Counted here so the rows above add up to the denominator.")
    if args.domain not in t.domains and t.total:
        print(f"  ⚠ {args.domain!r} appears in NONE of the {t.total} rows — check the "
              f"domain name against: {', '.join(sorted(t.domains))}")

    reg = _registry.load_registry(reg_path)
    if not any(_registry._active(m) for m in reg["mods"]):
        print("  ⚠ the registry has NO active mods, so every list below is about an empty "
              "install: run `x4modlist ingest` first")
    installed: dict[int, list[str]] = {}     # one page can carry several mods (add-on files)
    ignored: dict[int, list[str]] = {}       # on disk, but marked ignored in the registry
    unidentified = 0
    for m in reg["mods"]:
        if not m["auto"].get("installed"):
            continue
        active = _registry._active(m)
        nid, _fid, state = _registry.identity(m)
        if nid is None:
            unidentified += active
            continue
        label = m["id"] + ("" if state in _registry.TRUSTED_ID_STATES else " (unconfirmed id)")
        (installed if active else ignored).setdefault(int(nid), []).append(label)

    tracked = set(t.ids)
    have = set(installed)
    untracked = sorted(have - tracked)
    ignored_only = sorted((tracked & set(ignored)) - have)
    unowned = sorted(tracked - have - set(ignored))

    print(f"\ninstalled with a known Nexus id: {sum(map(len, installed.values()))} mod(s) "
          f"on {len(have)} Nexus page(s); the counts below are pages"
          + (f"   (+{unidentified} active mod(s) with no id — NOT counted either way)"
             if unidentified else ""))

    print(f"\ninstalled but NOT tracked: {len(untracked)} — no update notification for these")
    for nid in untracked[:args.limit]:
        print(f"   {nid:>7}  {', '.join(installed[nid])}")
    if len(untracked) > args.limit:
        print(f"   … {len(untracked) - args.limit} more (--limit)")

    if ignored_only:
        print(f"\ntracked, installed and marked ignored: {len(ignored_only)}")
        for nid in ignored_only[:args.limit]:
            print(f"   {nid:>7}  {', '.join(ignored[nid])}")
        if len(ignored_only) > args.limit:
            print(f"   … {len(ignored_only) - args.limit} more (--limit)")

    print(f"\ntracked but NOT installed: {len(unowned)} — followed, never adopted")
    for nid in unowned[:args.limit]:
        print(f"   {nid:>7}")
    if len(unowned) > args.limit:
        print(f"   … {len(unowned) - args.limit} more (--limit)")

    # The arithmetic must reconcile, or one of the three populations is wrong.
    print(f"\n{len(have & tracked)} of {len(have)} installed-with-id are tracked; "
          f"{len(have)} = {len(have & tracked)} tracked + {len(untracked)} not")
    return 0


def cmd_verify(args) -> int:
    """The identity burn-down list, with the denominator stated."""
    reg_path = _registry_path(args)
    reg = _registry.load_registry(reg_path)
    if _refuse_empty(reg, reg_path):
        return 2
    if getattr(args, "rescore", False):
        promoted, left = _rescore(reg)
        _registry.save_registry(reg, reg_path)
        _registry.write_dashboard(reg, _dash_path(reg_path))
        print(f"rescore: {promoted} promoted to `exact` (installed manifest name is "
              f"IDENTICAL to the upstream title), {left} left as guesses\n"
              f"         a near-match is deliberately NOT enough — one stored id whose "
              f"title merely CONTAINS the mod name is a different mod.\n")
    counts = _registry.unverified_summary(reg)
    active = sum(counts.values())
    trusted = sum(n for s, n in counts.items() if s in _registry.TRUSTED_ID_STATES)
    print(f"identity provenance over {active} active mods: {trusted} confirmed "
          f"(pinned/exact), {active - trusted} not")
    print(f"   (installed mods last scanned {_registry.ingested_on(reg)}; "
          "`x4modlist ingest` scans them again)")
    for state, n in sorted(counts.items()):
        print(f"   {n:4d}  {state}")

    review = _registry.needs_review(reg)
    if not review:
        print("\nnothing unconfirmed — every active identity is pinned, exact or off-nexus")
        return 0
    print(f"\n{len(review)} unconfirmed — anything upstream said about these may be a "
          f"different mod:")
    for m in sorted(review, key=lambda x: (_registry.identity(x)[2], x["id"])):
        a = m["auto"]
        nid, fid, state = _registry.identity(m)
        cur = (f"{nid}" + (f"/file {fid}" if fid else "") + f" {a.get('name') or ''}").strip() \
            if nid else "(no id)"
        cands = " | ".join(a.get("candidates") or [])
        print(f"  [{state:10}] {m['id']:42} -> {cur}"
              + (f"\n{'':16}candidates: {cands}" if cands else ""))
    print("\nfix with:  x4modlist resolve <id> <nexus_id> [--file <file_id>]"
          "\n           x4modlist resolve <id> none            (confirmed: no Nexus page)"
          "\n           x4modlist source  <id> steam:<n>|local|bundled:<mod-id>|<url>")
    # Exit 1: unconfirmed identities are findings, not an error. Usable as a gate.
    return 1


def cmd_ignore(args) -> int:
    reg_path = _registry_path(args)
    reg = _registry.load_registry(reg_path)
    m = _find(reg, args.id)
    if m is None:
        print(f"not in registry: {args.id}", file=sys.stderr)
        return 2
    m["human"]["ignored"] = True
    if args.reason:
        m["human"]["notes"] = args.reason
    _registry.save_registry(reg, reg_path)
    _registry.write_dashboard(reg, _dash_path(reg_path))
    print(f"ignored {args.id}")
    return 0


def cmd_mark(args) -> int:
    reg_path = _registry_path(args)
    reg = _registry.load_registry(reg_path)
    m = _find(reg, args.id)
    if m is None:
        print(f"not in registry: {args.id}", file=sys.stderr)
        return 2
    m["human"]["custom_edited"] = True
    if args.notes:
        m["human"]["notes"] = args.notes
    _registry.save_registry(reg, reg_path)
    print(f"marked {args.id} custom_edited=True")
    return 0


#: What a `search` result does NOT cover. Fixed text, printed after EVERY result (and
#: carried as `coverage` in --json): an empty page is a statement about this search, not
#: about Nexus. Names only; never describe a hit's description, which is not searched.
SEARCH_COVERAGE = (
    "searches mod names only, never descriptions",
    "hidden and removed mods are absent from this search",
    "Steam Workshop-only mods are absent",
    "an empty result means none within this coverage, not that none exist",
)

#: Static, actionable text for a failed search. NEVER built from `str(exc)`: a transport
#: or GraphQL error body can echo request headers, which carry the API key.
_SEARCH_FAILURES = {
    "NexusAuthError": "Nexus did not accept the request: X4_NEXUS_KEY is missing or was "
                      "refused. Set X4_NEXUS_KEY (environment or x4-paths.env).",
    "NexusRateLimited": "the Nexus rate limit is spent; try again later",
    "NexusUnreachable": "Nexus could not be reached (network failure)",
    "HarnessMissing": "the pinned harness core this toolkit ships (tools/modding_harness) "
                      "is missing, so search cannot run: reinstall the toolkit, or point "
                      "X4_TOOLKIT at a complete copy",
}


def _search_failure_reason(exc: BaseException) -> str:
    name = type(exc).__name__
    return f"{name}: {_SEARCH_FAILURES[name]}" if name in _SEARCH_FAILURES else name


def _search_registry_marks(args) -> tuple[dict | None, str]:
    """(marks, why-not): what the ACTIVE registry says is installed, by Nexus id.

    `marks` is None, with a reason, whenever the registry cannot be consulted -- an
    unconfigured location or a missing file. Never an empty registry: that would mark
    every candidate `new`, a statement about the modlist made by a missing setting.
    """
    path = Path(args.registry) if args.registry else _registry.DEFAULT_REGISTRY
    if path is None:
        return None, "the registry location is not configured (set X4_MODS or X4_REGISTRY, or pass --registry)"
    path = _registry._registry_file(Path(path))
    if not path.is_file():
        return None, f"the registry file does not exist: {path}"
    try:
        reg = _registry.load_registry(path)
    except (OSError, ValueError, YAMLError) as exc:
        return None, f"the registry could not be read ({type(exc.__cause__ or exc).__name__})"
    trusted: dict[int, list[str]] = {}
    guessed: dict[int, list[str]] = {}
    ignored: dict[int, list[str]] = {}
    active = unidentified = 0
    for m in reg["mods"]:
        if not _registry._active(m):
            nid = _registry.identity(m)[0]
            if nid is not None and m["auto"].get("installed"):
                ignored.setdefault(int(nid), []).append(m["id"])
            continue
        active += 1
        nid, _fid, state = _registry.identity(m)
        if nid is None:
            unidentified += 1
        elif state in _registry.TRUSTED_ID_STATES:
            trusted.setdefault(int(nid), []).append(m["id"])
        elif state == "guess":
            guessed.setdefault(int(nid), []).append(m["id"])
    return {"trusted": trusted, "guessed": guessed, "ignored": ignored, "active": active,
            "unidentified": unidentified, "ingested": _registry.ingested_on(reg)}, ""


def _search_reason_text(reason: str, result: dict) -> str:
    if reason == "malformed or duplicate candidates were excluded":
        return f"{result.get('malformed', 0)} malformed or duplicate candidate(s) were excluded"
    return reason


def cmd_search(args) -> int:
    """Nexus discovery (v2 GraphQL, names only): candidates with version/date/status.

    Read-only: it never writes the registry. Each candidate is marked against the ACTIVE
    registry (`have` = a pinned/exact id, `have?` = an unconfirmed guess, `new` = no
    active mod carries it; `ignored_as` names an installed mod that is marked ignored) -- or left unmarked, with the reason, when the registry
    cannot be consulted. A key is required; the failure text is static, never the
    exception message.
    """
    try:
        result = _nexus.discover(args.name, args.limit)
    except (_nexus.NexusError, RuntimeError, ValueError) as exc:
        result = {"v": 1, "provider": "nexus", "game": "x4foundations", "query": args.name,
                  "state": "unavailable", "candidates": [], "total": None, "returned": 0,
                  "malformed": 0, "limit": args.limit, "installed_evidence": "not_checked",
                  "reasons": [_search_failure_reason(exc)]}
    marks, why = _search_registry_marks(args)
    for row in result["candidates"]:
        if marks is None:
            row["local"], row["installed_as"] = None, []
        elif row["mod_id"] in marks["trusted"]:
            row["local"], row["installed_as"] = "have", marks["trusted"][row["mod_id"]]
        elif row["mod_id"] in marks["guessed"]:
            row["local"], row["installed_as"] = "have?", marks["guessed"][row["mod_id"]]
        else:
            row["local"], row["installed_as"] = "new", []
        row["ignored_as"] = marks["ignored"].get(row["mod_id"], []) if marks is not None else []
        row["installed_evidence"] = "registry" if marks is not None else "not_checked"
    result["installed_evidence"] = "registry" if marks is not None else "not_checked"
    result["registry"] = ({"status": "checked", "active_mods": marks["active"],
                           "active_without_nexus_id": marks["unidentified"]}
                          if marks is not None else {"status": "unavailable", "reason": why})
    result["installed_mods_scanned"] = marks["ingested"] if marks is not None else None
    result["coverage"] = list(SEARCH_COVERAGE)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(f"Nexus discovery: {result['state']} — {len(result['candidates'])} of "
              f"{result['total'] if result['total'] is not None else '?'} search matches")
        for row in result["candidates"]:
            tag = ""
            if row["local"] == "have":
                tag = f"  [have: {', '.join(row['installed_as'])}]"
            elif row["local"] == "have?":
                tag = f"  [have? unconfirmed id: {', '.join(row['installed_as'])}]"
            elif row["local"] == "new":
                tag = "  [new]"
            if row["ignored_as"]:
                tag = (tag if row["local"] != "new" else "") + \
                    f"  [installed, marked ignored: {', '.join(row['ignored_as'])}]"
            print(f"  [{row['mod_id']}] {row['name']}  v{row['version'] or '?'}  "
                  f"updated {row['updated_at'] or '?'}  status={row['status'] or '?'}{tag}")
            print(f"    {row['url']}")
        for reason in result["reasons"]:
            print("  " + _search_reason_text(reason, result))
        if marks is None:
            print(f"Local marking is unavailable ({why}); candidates were not checked "
                  "against installed mods.")
        else:
            print(f"Marked against {marks['active']} active registry mod(s), installed mods last "
                  f"scanned {marks['ingested']}: have = a "
                  "confirmed (pinned/exact) Nexus id, have? = an unconfirmed guess, new = "
                  "no active mod carries this id.")
            if marks["unidentified"]:
                print(f"  {marks['unidentified']} active mod(s) lack a Nexus id, so `new` "
                      "cannot rule those out.")
        print("Search matches are candidates, not proof of identity.")
        print("Coverage: " + "; ".join(SEARCH_COVERAGE) + ".")
    return 2 if result["state"] == "unavailable" else 0


@_paths.refuses_unconfigured
@_closedpipe.quiet_exit(finish=True)
def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass  # silent-ok: console encoding shim. Failure means the default codec
        # stays; it affects how output LOOKS, never what was examined.
    p = argparse.ArgumentParser(prog="x4modlist", description="X4 mod-registry triage tool (API-first).")
    p.add_argument("--version", action="version",
                   version=f"%(prog)s {__version__}")
    p.add_argument("--registry", help="path to modlist.yaml (default: dev\\_registry\\modlist.yaml)")
    sub = p.add_subparsers(dest="cmd", required=True)

    ps = sub.add_parser("search", help="discover Nexus candidates (names only) with version/date/status, marked have/have?/new against the registry; needs X4_NEXUS_KEY; does not change the registry")
    ps.add_argument("name", help="mod name or search text to look up on Nexus")
    ps.add_argument("--limit", type=int, choices=range(1, 101), default=15, metavar="1..100",
                    help="maximum search candidates to return (default: %(default)s)")
    ps.add_argument("--json", action="store_true", help="print structured provider status and candidate version/date metadata")
    ps.set_defaults(func=cmd_search)

    pi = sub.add_parser("ingest", help="scan installed extension folders (PRIMARY) into the "
                        "registry, cross-checked against the profile content.xml")
    pi.add_argument("--content", help="path to profile content.xml (secondary cross-check)")
    pi.add_argument("--dirs", help="comma-separated extension dirs to scan "
                    "(default: game-root extensions\\, profile extensions\\, Steam Workshop)")
    pi.add_argument("--installed-only", action="store_true", dest="installed_only",
                    help="skip the profile content.xml cross-check pass entirely")
    pi.add_argument("--build", default=None,
                    help="current game build id. Default: MEASURED from the installed Steam manifest through `x4_acf_buildid` in .claude/hooks/_x4-env.sh; when that cannot be read the registry records None (UNKNOWN, dashboard '?') with a warning naming the value it replaces. Never a guess: it used to default to a build id pinned in the source (F123)")
    pi.add_argument("--all", action="store_true",
                    help="content.xml cross-check: include disabled extensions too")
    pi.set_defaults(func=cmd_ingest)

    pr = sub.add_parser("refresh", help="refresh upstream metadata via Nexus/Steam API, and "
                        "say which mods have an update: upstream's newest MAIN file uploaded "
                        f"more than {UPDATE_GRACE_DAYS} days after the installed manifest's "
                        "date (both dates printed); an upload within that window reads "
                        "same-release?, not available")
    pr.add_argument("--ids", help="comma-separated content ids to refresh, installed or not "
                    "(default: every INSTALLED mod, enabled or not)")
    pr.add_argument("--seeded", action="store_true", help="only mods that already have a nexus_id")
    pr.add_argument("--limit", type=int, help="cap how many mods to process (API-call safety)")
    pr.add_argument("--force", action="store_true", help="ignore the once-per-day TTL")
    pr.add_argument("--no-resolve", action="store_true", help="skip A3 identity resolution")
    pr.add_argument("--dry-run", action="store_true", help="say which rows a refresh would fetch, search for or "
                    "skip, with no network, no key and no write")
    pr.set_defaults(func=cmd_refresh)

    pd = sub.add_parser("dashboard", help="regenerate WORKLIST.md from the registry")
    pd.set_defaults(func=cmd_dashboard)

    pn = sub.add_parser("needs-review", help="list entries needing a spot-check decision")
    pn.set_defaults(func=cmd_needs_review)

    prs = sub.add_parser("resolve", help="pin a mod's Nexus identity permanently (+fetch)")
    prs.add_argument("id", help="content.xml extension id")
    prs.add_argument("nexus_id", help="the correct Nexus mod id, or 'none' if it has no page")
    prs.add_argument("--file", type=int, help="file id, when this mod ships as a FILE on that "
                     "page (an add-on); the upstream version, and the update verdict (upload "
                     "date vs the installed manifest date), then follow that FILE and its "
                     "successors on the page (file_updates), not the page's newest MAIN file")
    prs.set_defaults(func=cmd_resolve)

    pso = sub.add_parser("source", help="record a non-Nexus origin (stops it being searched)")
    pso.add_argument("id", help="content.xml extension id")
    pso.add_argument("source", help="steam:<publishedfileid> | local | bundled:<mod-id> | <url>")
    pso.set_defaults(func=cmd_source)

    pv = sub.add_parser("verify", help="list identities that are guesses, with the denominator")
    pv.add_argument("--rescore", action="store_true",
                    help="offline: promote a guess to `exact` only where the installed "
                         "manifest name is IDENTICAL to the stored upstream title "
                         "(no API calls, no near-matches)")
    pv.set_defaults(func=cmd_verify)

    pt = sub.add_parser("tracked", help="what the ACCOUNT tracks on Nexus vs what is INSTALLED")
    pt.add_argument("--domain", default="x4foundations",
                    help="Nexus game domain (the endpoint is account-wide across all games) (default: %(default)s)")
    pt.add_argument("--limit", type=int, default=20, help="rows to show per list (default: %(default)s)")
    pt.set_defaults(func=cmd_tracked)

    pig = sub.add_parser("ignore", help="mark a junk/personal mod out of the active worklist")
    pig.add_argument("id", help="content.xml extension id")
    pig.add_argument("--reason", help="note why")
    pig.set_defaults(func=cmd_ignore)

    pm = sub.add_parser("mark", help="mark a mod as custom-edited (for /x4-update-mod)")
    pm.add_argument("id", help="content.xml extension id")
    pm.add_argument("--custom", action="store_true", help="(implied) set custom_edited")
    pm.add_argument("--notes", help="what you edited")
    pm.set_defaults(func=cmd_mark)

    # `changed` / `snapshot` — localise a moved freshness fingerprint (F56).
    # They live on x4modlist because it already owns the installed-mod domain;
    # a new CLI would have had to re-learn packed-vs-loose reading, mod scope,
    # DLC prefixes and unreadable-file honesty from scratch.
    from x4validate import _changed
    _changed.register(sub)

    from x4validate import _downloads
    _downloads.register(sub)

    args = p.parse_args(argv)
    try:
        return args.func(args)
    except _registry.RegistryFileError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
