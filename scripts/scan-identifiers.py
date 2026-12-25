#!/usr/bin/env python3
r"""Fail if a contributor's personal identifier is embedded in a tracked FILE.

WHAT THIS IS FOR, and what it is deliberately NOT for
-----------------------------------------------------
A machine-local identifier -- a username inside a path, a personal folder name --
reaching a public file is an accident. **Deliberate attribution is not.** The
copyright holder in LICENSE and the repo owner in every clone URL are published
on purpose, and a check that flagged those would be wrong every single run and
would therefore be ignored within a week.

So the forbidden list is DERIVED, then narrowed:

    every name/email in this repo's own commit metadata
      MINUS anything appearing in LICENSE        (deliberate attribution)
      MINUS the repo owner's handle              (it is in every clone URL)
      MINUS generic platform words               (github, noreply, ...)
      PLUS  $EXTRA_FORBIDDEN, one per line       (optional, from a repo secret)

Deriving from `git log` rather than hardcoding means the workflow does not have
to spell out what it is guarding against, and it keeps working as contributors
change. The optional secret covers anything git does not know about -- an old
handle, a private folder name.

MEASURED on this repo 2026-08-24, which is why the narrowing exists: the naive
form (git log tokens, no narrowing) produced 9 hits across 3 tokens, and only
3 of them were real. `GitHub` matched 4 files including this very workflow, and
`WingedGuardian` matched LICENSE and README -- i.e. it would have demanded the
removal of the copyright line.

WHY IT PRINTS NO MATCHED TEXT
-----------------------------
CI logs are public. A guard that echoes the string it caught publishes the thing
it exists to suppress. Only `path:line` is ever printed.

Exit codes: 0 clean - 1 identifiers found - 2 cannot run (so a failure to scan
can never be mistaken for a clean scan) - 3 nothing found, but the profile-id walk
was PARTIAL: a known X4 profile location exists and could not be read, so a profile
id kept there was never banned. NOT clean (FX-B3); make the location readable and
re-run. X4_PROFILE does not lift it (FX-B4): naming one id says nothing about the
others an unreadable location may hold.
"""

from __future__ import annotations

import os
import re
import pathlib
import subprocess
import sys
from pathlib import Path

#: Platform and service words that show up as commit-metadata tokens but identify
#: nobody. Lowercase; compared case-insensitively.
GENERIC = {
    "github", "noreply", "users", "gmail", "yahoo", "hotmail", "outlook",
    "actions", "action", "anthropic", "claude", "localhost", "example",
}

#: Below this length a token is too collision-prone to be evidence of anything
#: ("Jay" would match "Jayne", "jayson", and any three letters in a hash).
MIN_TOKEN = 5

#: ACCOUNT IDENTIFIERS, which commit metadata does not know about.
#:
#: The token scan above derives everything from git author names and emails, so it
#: catches a username and nothing else. MEASURED 2026-08-31: a test fixture carried a
#: real Windows username AND the author's 8-digit Egosoft profile id, which identifies
#: their game account. The username was caught; the profile id was caught only BY
#: ACCIDENT, because it sat on the same line. On a line of its own it would have shipped.
#:
#: Keyed on the surrounding PATH, never on the digits: a bare 8-digit number appears in
#: hashes, sizes and timestamps everywhere, and a check that floods is one you learn to
#: ignore.
ACCOUNT_PATTERNS = [
    (re.compile(r"egosoft[/\\]x4[/\\](\d{4,})", re.I), "an X4 profile id"),
    # An absolute Windows user path. Requires a trailing separator AND more path, so an
    # illustrative bare `C:\Users\...` in prose does not fire.
    #
    # This lived as a hand-rolled grep in ci.yml until 2026-09-01, where it had no idea
    # placeholders existed -- so the GENERIC fixtures that replaced a real leak made CI
    # red (7 hits across 2 files). Two implementations of one predicate that disagree is
    # worse than either alone: the workflow copy is the one nobody can test, and the
    # selftest below is what makes this copy honest.
    (re.compile(r"[a-z]:[/\\]+users[/\\]+([A-Za-z0-9_.-]+)[/\\]+[A-Za-z0-9_.-]", re.I),
     "an absolute user path"),
    # THE SAME PATH, SPELLED THE OTHER FOUR WAYS. The pattern above requires a DRIVE
    # LETTER, so it is blind to every non-`C:` spelling of the identical identifier --
    # and the selftest could not see that, because all six of its path twins are
    # drive-letter forms. An instrument that holds the spelling axis constant cannot
    # reach a defect on that axis, however many cases it carries (CLAUDE.md #37).
    #
    # MEASURED 2026-09-05: the Git Bash form (the shell this repo runs in), the cygwin
    # form, a UNC admin share and a POSIX home all passed unflagged. The Git Bash
    # spelling already appears in 5 tracked files.
    #
    # The capture requires a LEADING ALPHANUMERIC, so the elided form those five files
    # carry is not a hit -- an ellipsis is not a username.
    (re.compile(r"(?:/cygdrive)?/[a-z]/users/+([A-Za-z0-9][A-Za-z0-9_.-]*)/+[A-Za-z0-9_.-]", re.I),
     "an absolute user path (Git Bash / cygwin spelling)"),
    (re.compile(r"//[A-Za-z0-9_.-]+/[a-z][$]/users/+([A-Za-z0-9][A-Za-z0-9_.-]*)/+[A-Za-z0-9_.-]", re.I),
     "an absolute user path (UNC admin share)"),
    # `/home/` ONLY, and deliberately not a bare `/Users/`. Case-insensitive `/users/`
    # would match every REST URL of the shape `api.example.com/users/<name>/repos`, and
    # a check that floods is one you learn to ignore -- this file's own standard, three
    # comments up. The macOS `/Users/<name>/` spelling is therefore NOT covered; it is
    # reachable only for a contributor on macOS whose OS username differs from their git
    # identity, since the token scan catches the name itself in every other case.
    (re.compile(r"/home/+([A-Za-z0-9][A-Za-z0-9_.-]*)/+[A-Za-z0-9_.-]", re.I),
     "a POSIX home path"),
    # A NEXUS API KEY given a value. Each user supplies their own; a published one is a leaked
    # credential. This was a grep in ci.yml, which knew only the quoted `NAME="value"` form and
    # printed the line it matched, key included, to a public log. Two patterns: that form with
    # any value of 8 or more, and every other spelling (env file, JSON, YAML, setx, a call's
    # second argument), where only a long value mixing upper case, lower case and digits counts,
    # and never another X4_ name: prose, paths and the invented keys in tests stay clean.
    (re.compile(r"X4_NEXUS_KEY[^A-Za-z_]{0,4}=[^A-Za-z_]{0,4}[\"']([A-Za-z0-9]{8,})"),
     "a Nexus API key"),
    (re.compile(r"X4_NEXUS_KEY[^A-Za-z0-9_]{1,12}(?!X4_)"
                r"((?=[A-Za-z+/=_-]*[0-9])(?=[A-Z0-9+/=_-]*[a-z])(?=[a-z0-9+/=_-]*[A-Z])[A-Za-z0-9+/=_-]{16,})"),
     "a Nexus API key"),
]

#: Values that are obviously stand-ins. Without this the scan fires on the generic
#: fixture that REPLACED the real one, which would train everyone to pass --no-verify.
PLACEHOLDER_IDS = {"12345678", "00000000", "11111111", "1234", "99999999"}

#: Stand-in USERNAMES for the user-path pattern. Kept separate from the ids above on
#: purpose: `87654321` is a placeholder-looking number that the profile-id twin needs
#: to FIRE on, so one shared set would have made that twin silently vacuous.
PLACEHOLDER_USERS = {"tester", "user", "username", "you", "x", "someone", "youruser",
                     "public", "all users", "default", "example", "me", "dev"}


#: THE BARE PROFILE ID (v4.0.0 review, R6-02/R7-1 follow-up). The pattern above catches an
#: id only inside an `egosoft/x4/<id>` path, so a test that wrote it BARE ("profile <id>")
#: shipped and had to be scrubbed from history. Banning the 8-digit SHAPE would flood (see
#: above), so the actual VALUES are derived on the machine where the scan runs and banned
#: as whole digit runs: the configured X4_PROFILE's last component, and every
#: `Documents/Egosoft/X4/<digits>` folder that exists locally. Nothing is hardcoded here
#: and the value is never printed -- only how many were derived. In CI no profile exists, so
#: nothing is derived and the run says so.
#:
#: `X4_SCAN_HOME` replaces the home folder the walk starts from: a TEST seam, so a sandbox
#: run never derives (and so never handles) the developer's real id.
_PROFILE_ID = re.compile(r"^\d{4,}$")


def _profile_values() -> list[str]:
    """X4_PROFILE from the environment, else from the toolkit's path config (never fatal)."""
    vals = []
    if os.environ.get("X4_PROFILE"):
        vals.append(os.environ["X4_PROFILE"])
    else:
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools" / "x4validate"))
            from x4validate import _paths  # noqa: PLC0415 -- optional, stdlib-only fallback below
            prof = _paths.profile()
            if prof:
                vals.append(str(prof))
        except Exception:  # noqa: BLE001 -- no config / no package: the env and the walk remain
            pass
    return vals


def _profile_docs_dirs() -> list[Path]:
    """Every place X4 keeps its profile folders: Windows Documents (plain and OneDrive-
    redirected) and the native Linux client's ~/.config/EgoSoft/X4 (FX-B2, delta review: the
    walk covered the two Windows ones only, so a Linux machine derived nothing, silently)."""
    home = Path(os.environ["X4_SCAN_HOME"]) if os.environ.get("X4_SCAN_HOME") else Path.home()
    return [home / "Documents" / "Egosoft" / "X4", home / "OneDrive" / "Documents" / "Egosoft" / "X4",
            home / ".config" / "EgoSoft" / "X4"]


def profile_ids_from(values: list[str], docs_dirs: list[Path],
                     unreadable: list[Path] | None = None) -> set[str]:
    """Pure: the profile ids named by `values` (paths; the last component) and found as
    `<digits>` folders under `docs_dirs`. Placeholders are never ids.

    *unreadable*, when given, receives every location that EXISTS but could not be read --
    the walk was PARTIAL (FX-B2). Per call (FX-B3): it was a module-global list that grew
    on every call, so a second walk inherited the first one's failures."""
    out: set[str] = set()
    for v in values:
        name = Path(str(v).rstrip("/" + chr(92)).replace(chr(92), "/")).name
        if _PROFILE_ID.match(name):
            out.add(name)
    for d in docs_dirs:
        try:
            out |= {e.name for e in d.iterdir() if e.is_dir() and _PROFILE_ID.match(e.name)}
        except FileNotFoundError:
            continue                       # not this platform's location: nothing to read
        except OSError:
            # Exists, could not be read: the walk is PARTIAL. macOS (UNVERIFIED -- no Mac here):
            # a privacy-protected ~/Documents answers EPERM, and if it does so for a folder
            # that does not exist too, an absent location cannot be told from a hidden one
            # without that access. It then fails CLOSED here (exit 3), never clean.
            if unreadable is not None:
                unreadable.append(d)
            continue
    return out - PLACEHOLDER_IDS


def profile_walk_note(unreadable: list[Path]) -> str:
    """How much of the profile-id walk actually ran -- PARTIAL when a known location exists
    but could not be read (FX-B2: such a location was skipped in silence). *unreadable* is
    the list THAT walk filled (`profile_ids_from`)."""
    dirs = _profile_docs_dirs()
    # FX-B4: ONE classification. It counted `d.is_dir()`, which is False for a location the
    # walk could not read -- "0 of 3 exist; PARTIAL -- 1 could not be read" -- and which
    # RE-RAISES EPERM (pathlib ignores only ENOENT/ENOTDIR/EBADF/ELOOP), so a permission
    # refusal crashed the note after the walk had recorded it. os.path.isdir never raises.
    seen = {str(d) for d in unreadable}
    present = [d for d in dirs if str(d) in seen or os.path.isdir(d)]
    note = ("profile-id walk: %d of %d known profile location(s) exist here"
            % (len(present), len(dirs)))
    if unreadable:
        note += ("; PARTIAL -- %d could not be read, so an id there is NOT banned: %s"
                 % (len(unreadable), ", ".join(str(d) for d in unreadable)))
    return note


def derived_profile_ids(unreadable: list[Path] | None = None) -> set[str]:
    return profile_ids_from(_profile_values(), _profile_docs_dirs(), unreadable)


def _partial_verdict(unreadable: list[Path]) -> int:
    """Exit 3 and why, for a scan that found nothing over a PARTIAL profile-id walk."""
    # FX-B4 (reviewer I): it also advised "or name the id through X4_PROFILE" -- and exit 3
    # stood regardless, correctly: one named id says nothing about the others the unreadable
    # location may hold. Only the remedy that works is named.
    print(f"::error::nothing found, but the profile-id walk was PARTIAL: {len(unreadable)} "
          f"known profile location(s) exist and could not be read, so a profile id there was "
          f"never banned. This is NOT a clean result (exit 3). Make the location(s) readable "
          f"and re-run.")
    return 3


def profile_id_match(line: str, ids: set[str]) -> bool:
    """A derived id as a WHOLE digit run: never a substring of a longer number."""
    return any(re.search(r"(?<!\d)" + re.escape(i) + r"(?!\d)", line) for i in ids if i in line)


def _git(*args: str) -> str:
    out = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    if out.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {out.stderr.strip()[:200]}")
    return out.stdout


def commit_identities() -> set[str]:
    """Names and emails from this repo's own history, plus email local parts."""
    toks: set[str] = set()
    for line in _git("log", "--format=%an%n%ae%n%cn%n%ce").splitlines():
        line = line.strip()
        if not line:
            continue
        toks.add(line)
        if "@" in line:
            toks.add(line.split("@", 1)[0])
    return toks


def allowed(repo: str | None) -> set[str]:
    """Identifiers that are published ON PURPOSE and must never be flagged."""
    ok = set(GENERIC)
    licence = Path("LICENSE")
    if licence.is_file():
        # Anything in the copyright notice is deliberate by definition.
        ok |= {w.lower() for w in re.findall(r"[A-Za-z0-9_.-]{%d,}" % MIN_TOKEN,
                                             licence.read_text(encoding="utf-8",
                                                               errors="replace"))}
    if repo:  # "owner/name" from $GITHUB_REPOSITORY -- it is in every clone URL
        ok |= {p.lower() for p in repo.replace("/", " ").split()}
    return ok


def forbidden_tokens() -> tuple[list[str], list[str]]:
    """Return (tokens_to_ban, notes_for_the_log)."""
    notes: list[str] = []
    derived = commit_identities()
    ok = allowed(os.environ.get("GITHUB_REPOSITORY"))

    banned = set()
    for t in derived:
        if len(t) < MIN_TOKEN:
            continue
        if t.lower() in ok:
            continue
        # A multi-word name ("Firstname Lastname") is allowed if either part is.
        # The placeholder is deliberately synthetic: an earlier draft used a REAL
        # contributor's name here as the illustration, which made this guard an
        # instance of the thing it bans. It caught itself on the next run.
        if any(part.lower() in ok for part in re.split(r"[\s@.]+", t) if part):
            continue
        banned.add(t)

    extra = [ln.strip() for ln in os.environ.get("EXTRA_FORBIDDEN", "").splitlines()]
    extra = [e for e in extra if e]
    if extra:
        notes.append(f"{len(extra)} extra identifier(s) supplied via EXTRA_FORBIDDEN")
    banned |= set(extra)

    notes.append(f"{len(derived)} identity token(s) in commit metadata, "
                 f"{len(banned)} banned after allowing deliberate attribution")
    return sorted(banned), notes


def population() -> tuple[list[str], list[str]]:
    """(tracked, untracked). Both ship; only one is in `git ls-files`.

    MEASURED 2026-08-29: this scanner reported "scanning 200 tracked file(s) ...
    clean" over a port whose NEW file was untracked -- so the file most likely to
    carry a leak was the one file never examined. `ls-files` reports the INDEX,
    and your newest work is by definition not in it yet.

    In CI this changes nothing: `actions/checkout` produces a tree with no
    untracked files, so the second list is empty. It is the LOCAL pre-push run
    that this fixes, which is exactly where the miss happened.

    `--exclude-standard` keeps ignored build output out -- that is not work.
    """
    tracked = [f for f in _git("ls-files").splitlines() if f]
    untracked = [f for f in _git("ls-files", "--others", "--exclude-standard")
                 .splitlines() if f]
    return tracked, untracked


def merged_population(tracked: list[str], untracked: list[str]) -> list[str]:
    """Pure, so the selftest can prove untracked files are really included."""
    return sorted(set(tracked) | set(untracked))


def account_match(line: str) -> str | None:
    """What account identifier this line carries, or None. Placeholders excluded.

    ONE implementation, called by both the scan and the selftest. A selftest that
    re-implements the predicate can only ever prove the two copies agree, which is the
    least interesting thing it could tell you.
    """
    # EVERY occurrence on the line, not the first (FX-G3, v4.0.0 delta review). `search`
    # stopped at the first match, so a placeholder EARLIER on a line (`C:/Users/tester/...`)
    # was skipped and hid a real identifier LATER on the same line. MEASURED: None.
    for rx, what in ACCOUNT_PATTERNS:
        for m in rx.finditer(line):
            val = m.group(1)
            if val in PLACEHOLDER_IDS or val.lower() in PLACEHOLDER_USERS:
                continue
            # An ELISION is not a name. `C:/Users/.../AppData/...` is how these comments
            # already redact a path, and firing on it would demand "fixing" three lines
            # that are the redaction. MEASURED: 3 of 3 first hits were exactly this.
            if not re.search(r"[A-Za-z0-9]", val):
                continue
            return what
    return None


def _account_hit(line: str) -> bool:
    return account_match(line) is not None


def selftest() -> int:
    """A guard that cannot be shown to fail proves nothing. One twin per clause."""
    checks = [
        ("a tracked file is scanned",
         merged_population(["a.py"], []) == ["a.py"]),
        ("an UNTRACKED file is scanned too -- the whole point",
         merged_population(["a.py"], ["new.py"]) == ["a.py", "new.py"]),
        ("a file that is both is counted once",
         merged_population(["a.py"], ["a.py"]) == ["a.py"]),
        ("an untracked file ALONE still forms a population",
         merged_population([], ["new.py"]) == ["new.py"]),
        ("an empty population stays empty, so the caller can refuse",
         merged_population([], []) == []),
        # --- account identifiers: one twin per clause, both directions ---
        # The must-FIRE id is ASSEMBLED, never written as a literal 8-digit run. A
        # realistic id spelled out here would be caught by this very scan on its own
        # file -- which it was, on the first run, and the id it caught was the real one
        # this check exists to stop. The must-NOT-fire cases can be literals: they are
        # placeholders by definition.
        ("a REAL-shaped X4 profile id in a path is caught",
         _account_hit("PROF = 'C:/Users/x/Documents/Egosoft/X4/" + "8765" + "4321'")),
        ("...with BACKSLASHES too, which is how Windows writes it",
         _account_hit(r"PROF = 'C:\Users\x\Documents\Egosoft\X4" + chr(92) + "8765" + "4321'")),
        ("a PLACEHOLDER id is NOT caught, or the fix would trip the check",
         not _account_hit("PROF = 'C:/Users/tester/Documents/Egosoft/X4/12345678'")),
        ("a bare 8-digit number is NOT caught -- a flooding check gets ignored",
         not _account_hit("blob sha " + "8765" + "4321 size 12345678")),
        ("an unrelated Egosoft path with no id is NOT caught",
         not _account_hit("see Documents/Egosoft/X4/ for the profile folder")),
        # --- absolute user paths: moved here from ci.yml, which had no placeholders ---
        ("a REAL-shaped absolute user path is caught",
         _account_hit("SRC = 'C:/Users/" + "dev" + "user/Desktop/Modding'")),
        ("...with BACKSLASHES too",
         _account_hit(r"SRC = 'C:\Users" + chr(92) + "dev" + r"user\Desktop\Modding'")),
        ("a PLACEHOLDER username is NOT caught, or the generic fixtures trip CI",
         not _account_hit("PROF = 'C:/Users/tester/Documents/Egosoft/X4/12345678'")),
        ("an illustrative bare C:\\Users\\... in prose is NOT caught",
         not _account_hit("paths look like C:" + chr(92) + "Users" + chr(92) + "...")),
        # --- THE SPELLING AXIS, which every twin above holds constant ------------
        # All six path cases above are DRIVE-LETTER forms, so no number of them could
        # ever reach a defect in a non-`C:` spelling -- and there was one. MEASURED
        # 2026-09-05: the Git Bash form (the shell this repo runs in), cygwin, a UNC
        # admin share and a POSIX home all passed unflagged.
        ("the GIT BASH spelling of an absolute user path is caught",
         _account_hit("SRC = '/c/Users/" + "dev" + "user/Desktop/Modding'")),
        ("the CYGWIN spelling is caught",
         _account_hit("SRC = '/cygdrive/c/Users/" + "dev" + "user/Desktop'")),
        ("a UNC ADMIN SHARE spelling is caught",
         _account_hit("SRC = '//host/c$/Users/" + "dev" + "user/Desktop'")),
        ("a POSIX HOME path is caught",
         _account_hit("SRC = '/home/" + "dev" + "user/work'")),
        ("the ELIDED Git Bash form already in 5 tracked files is NOT caught",
         not _account_hit("Git Bash writes '/c/Users/...' and Windows 'C:/Users/...'")),
        ("a REST url with a /users/ segment is NOT caught -- a flooding check gets ignored",
         not _account_hit("GET https://api.example.com/users/alice/repos")),
        ("a path with a user segment but nothing after it is NOT caught",
         not _account_hit("cd C:/Users/")),
        ("an ELIDED user path is NOT caught -- that IS the redaction",
         not _account_hit('received "C:/Users/.../AppData/Local/Temp/x/docs"')),
        ("...but a name that merely CONTAINS a dot still is",
         _account_hit("SRC = 'C:/Users/" + "ada" + ".lovelace/Desktop'")),
        # --- EVERY occurrence on a line (FX-G3): a placeholder first must not hide a real one ---
        ("a PLACEHOLDER path EARLIER on the line does not hide a real one LATER",
         _account_hit("cp C:/Users/tester/a C:/Users/" + "dev" + "user/Desktop/b")),
        ("...nor does an ELIDED one",
         _account_hit("C:/Users/.../x and C:/Users/" + "dev" + "user/work")),
        ("...nor a placeholder profile id before a real one",
         _account_hit("Egosoft/X4/12345678 vs Egosoft/X4/" + "8765" + "4321")),
        ("TWIN: two placeholders on one line are still NOT caught",
         not _account_hit("cp C:/Users/tester/a C:/Users/youruser/b")),
        # --- a Nexus API key, in the forms config files and shells use (ASSEMBLED, see above) ---
        ("a Nexus key in an env file, unquoted, is caught",
         _account_hit("X4_NEXUS_" + "KEY=" + "aB3dE" + "fG7hJ" * 4)),
        ("...as JSON, the shape of settings.json",
         _account_hit('"X4_NEXUS_' + 'KEY": "' + "aB3dE" + "fG7hJ" * 4 + '"')),
        ("...as YAML", _account_hit("X4_NEXUS_" + "KEY: " + "aB3dE" + "fG7hJ" * 4)),
        ("...through setx", _account_hit("setx X4_NEXUS_" + "KEY " + "aB3dE" + "fG7hJ" * 4)),
        ("...quoted after =, where 8 characters are enough",
         _account_hit("X4_NEXUS_" + 'KEY="' + "abcd" + 'efgh"')),
        ("a sentence that names the variable is NOT caught",
         not _account_hit("Set X4_NEXUS_KEY (environment or x4-paths.env), then re-run.")),
        ("a list of long variable names is NOT caught",
         not _account_hit('KEYS = ("X4_NEXUS_KEY", "X4_NO_PYTHON_FALLBACK")')),
        ("a value taken from another variable is NOT caught",
         not _account_hit('X4_NEXUS_KEY="${X4_NEXUS_KEY_FROM_SECRET}"')),
        ("a path after the variable is NOT caught",
         not _account_hit("Set `X4_NEXUS_KEY` (tools/x4validate/x4modlist reads it).")),
        ("a placeholder value is NOT caught", not _account_hit('setx X4_NEXUS_KEY "<your-key>"')),
        # --- the BARE profile id: only a DERIVED value, never the 8-digit shape -------
        # Synthetic and ASSEMBLED (see above); derived through the same pure function the
        # scan uses, from a profile PATH, as on a real machine.
        ("a DERIVED profile id, written BARE, is caught",
         profile_id_match("see profile " + "4242" + "4242 for the save",
                          profile_ids_from(["C:/x/Egosoft/X4/" + "4242" + "4242"], []))),
        ("an unrelated 8-digit number is NOT caught -- only a derived value is banned",
         not profile_id_match("size " + "7171" + "7171",
                              profile_ids_from(["C:/x/Egosoft/X4/" + "4242" + "4242"], []))),
        ("a derived id INSIDE a longer number is NOT caught",
         not profile_id_match("sha 9" + "4242" + "42429",
                              profile_ids_from(["C:/x/Egosoft/X4/" + "4242" + "4242"], []))),
        ("a PLACEHOLDER-named profile folder derives nothing",
         profile_ids_from(["C:/x/Egosoft/X4/12345678"], []) == set()),
    ]
    bad = [n for n, ok in checks if not ok]
    for n, ok in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {n}")
    print("")
    print(f"  selftest: {len(checks) - len(bad)}/{len(checks)} passed")
    return 1 if bad else 0


#: The measured threshold, from the fu-hang investigation: a Windows native process
#: whose TMP/TEMP env var is this long (and exists) spins forever inside
#: CreateProcessW (-> BasepQueryAppCompat -> GetTempPathW) the first time it starts a
#: child of its own -- 260 characters was fine, 261 hung. This scanner's own `git`
#: children can do exactly that, so a long-TMP environment is a real hang risk here,
#: not a hypothetical one: it is what made this exact script spin for 15 hours in one
#: real run.
TMP_HANG_THRESHOLD = 260


def _tmp_hang_risk(environ: "os._Environ[str] | dict", is_windows: bool):
    """(var, length) of a TMP/TEMP long enough to trigger the Windows CreateProcessW
    hang this scanner was itself caught by, or None. Pure and parameterised on
    *environ*/*is_windows* rather than reading `os.environ`/`os.name` directly, so a
    test can drive both branches without needing an actual 261-character path AND
    without needing to run this on a real Windows machine to prove the branch fires.

    TMPDIR is deliberately NOT checked here: it is the POSIX name, irrelevant to the
    Windows-only hang this guards against, and checking it would risk a false
    refusal on a machine where it happens to be set to something long and harmless.
    """
    if not is_windows:
        return None
    for var in ("TMP", "TEMP"):
        val = environ.get(var)
        if val and len(val) > TMP_HANG_THRESHOLD:
            return var, len(val)
    return None


#: The scan is anchored to THIS FILE's repository, never to the caller's directory.
#:
#: MEASURED 2026-09-01, the same script from three places:
#:   repo root   234 tracked, 6 identifiers, clean            (correct)
#:   scripts/      6 tracked, 7 identifiers, FALSE FAILURE    (LICENSE unreadable, so
#:                                                             the owner handle stopped
#:                                                             being allow-listed)
#:   another repo 186 tracked, 34 hits -- a report about a COMPLETELY DIFFERENT
#:                repository, in the toolkit's name. That is the dangerous direction:
#:                a wrong population that still prints a verdict.
#: scripts/test-hooks.sh invokes this without cd'ing, which is how it stayed unnoticed.
def _anchor_to_repo_root() -> None:
    import os
    os.chdir(pathlib.Path(__file__).resolve().parent.parent)


def _token_hit(low: str, lowered: list) -> bool:
    """Is a banned token present as a WORD, not as a substring?

    The tree scan uses a bare `t in low`, and that is survivable THERE because a
    tree can be cleaned: a false positive costs one edit. Over HISTORY it is not,
    because history cannot be cleaned — every false positive is permanent noise
    on a check whose own docstring argues that "a check which cries wolf gets
    ignored".

    MEASURED by the round-2 reviewer over this repo's full history: 5 flagged
    commits, of which **4 were a 5-character banned token sitting inside a 22-25
    character snake_case identifier**. An 80% false-positive rate. A word-boundary
    test keeps the one true hit and drops all four.

    Boundary is non-word-character or string edge, so `foo_bar` does NOT match the
    token `foo` while `foo/bar`, `"foo"` and a bare `foo` all do. Applied only
    here: the tree scan keeps its stricter substring behaviour, where over-
    reporting is cheap and under-reporting is not.
    """
    for t in lowered:
        if t not in low:
            continue
        if re.search(r"(?<![0-9a-z_])" + re.escape(t) + r"(?![0-9a-z_])", low):
            return True
    return False


def scan_history(rng: str, banned: list[str], ids: set[str] | None = None) -> int:
    """Scan the diff every commit in *rng* INTRODUCES. Tree-clean is not enough.

    ★ `git push` publishes COMMITS, not the working tree. An identifier that was
    committed and later removed is still in the objects and still public after the
    push -- and every other check in this repo, this script's own default mode
    included, scans the TREE. So all of them return clean on exactly the case that
    matters, which is the case where somebody noticed and fixed it.

    MEASURED 2026-09-07, and the trigger was real rather than hypothetical: a
    concurrent session hardcoded a profile path (`.../Documents/Egosoft/X4/<profile
    id>/save/...`) into a tracked test file, caught it themselves, and replaced it.
    Only a history scan could establish whether it had reached a commit. It had not
    -- zero occurrences of the username or the profile id across all 274 commits --
    but "clean" and "assumed clean" are different states and only this told them
    apart.

    ⚠ Two TREE-scanning instruments disagreeing about this is expected and is not a
    bug in either: they run at different moments, and the tree changes between them.
    Two moments, not two populations.

    Only ADDED lines (`+`) count: a commit that REMOVES an identifier is the fix, not
    the defect, and flagging it would make the remedy trip the check.
    """
    # `git rev-list A..A` is an ERROR ("Invalid revision range"), not an empty
    # list, so an empty range arrives here as a RuntimeError from `_git` rather
    # than as `[]`. Both are the same state -- nothing was scanned -- and both must
    # refuse rather than fall through to a clean-looking exit.
    try:
        shas = _git("rev-list", rng).split()
    except RuntimeError as exc:
        print(f"::error::cannot resolve the range {rng} ({exc}), so a clean "
              f"history result would prove nothing.")
        return 2
    if not shas:
        print(f"::error::no commits in {rng}, so a clean history result would "
              f"prove nothing.")
        return 2
    lowered = [t.lower() for t in banned]
    found = 0
    # `git show` prints "Binary files ... differ" with no `+` line, so a binary
    # blob's CONTENT is unreadable here while the TREE scan can read it. Counted
    # and disclosed rather than rounded away: measured 0 in v3.0.0..HEAD and 1 in
    # all history (the vendored BaseX jar, still tracked, so tree mode covers its
    # current content). The residual hole is a binary committed then removed.
    binary = 0
    for sha in shas:
        try:
            raw = subprocess.run(["git", "show", "--format=", "--unified=0", sha],
                                 capture_output=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError) as exc:
            print(f"::error::could not read commit {sha[:9]}: {exc}")
            return 2
        # THE MESSAGE IS PART OF THE COMMIT, and `git show --format=` suppresses it.
        # A mode whose whole premise is "a push publishes COMMITS, not the working
        # tree" applied that premise to the BLOB only, so neither this scan nor the
        # tree scan could see a path pasted into a commit message.
        #
        # NOT hypothetical: the round-2 reviewer measured exactly one commit-message
        # hit in this repository's 278-commit history, an absolute user path carrying
        # a real identity token, present in NO tracked file (so tree mode is correctly
        # clean about it). It predates v3.0.0 and is already public, so it does not
        # gate -- but it is the single case this instrument was built for and the
        # instrument walked past it.
        try:
            msg = _git("log", "-1", "--format=%B", sha)
        except RuntimeError as exc:
            print(f"::error::could not read the message of {sha[:9]} ({exc}); "
                  f"a commit whose message was not read cannot be reported clean")
            return 2
        if b"Binary files" in raw or b"GIT binary patch" in raw:
            binary += 1
        scanned_lines = [("message", l) for l in msg.splitlines()]
        for line in raw.decode("utf-8", "replace").splitlines():
            if not line.startswith("+") or line.startswith("+++"):
                continue
            scanned_lines.append(("diff", line))

        for _channel, line in scanned_lines:
            low = line.lower()
            account = account_match(line)
            hit = _token_hit(low, lowered) or account or profile_id_match(line, ids or set())
            if hit:
                # The SHA and nothing else. Echoing the line would publish the very
                # thing being suppressed, in a log that is itself public.
                # A leaked key is named as one: it has to be revoked, not only removed.
                print(f"::error::commit {sha[:9]} introduces {account or 'a contributor identifier'}; "
                      f"it is in the history and a push publishes it")
                found += 1
                break
    print(f"  history: {len(shas)} commit(s) in {rng} scanned against "
          f"{len(banned)} identifier(s), channels: commit MESSAGE + added "
          f"diff lines"
          + (f"; {binary} commit(s) carry a BINARY diff whose CONTENT this "
             f"mode cannot read" if binary else ""))
    if found:
        print(f"::error::{found} commit(s) in {rng} carry a contributor identifier. "
              f"Removing it from the TREE does not remove it from the history.")
        return 1
    print(f"clean {chr(8212)} no commit in {rng} introduces one.")
    return 0


def main() -> int:
    # Refuse rather than hang. This scanner is about to spawn `git`, and `git`
    # itself can spawn a child of its own -- exactly the shape that hung for 15
    # hours in one real run. Checked before ANYTHING else, including --selftest:
    # a subprocess.run() timeout does not help here (CreateProcessW never
    # returns, so the child is never even reported started), so the only
    # correct move is to never spawn in the first place.
    risk = _tmp_hang_risk(os.environ, os.name == "nt")
    if risk:
        var, length = risk
        print(f"::error::${var} is {length} characters long, above the measured "
              f"{TMP_HANG_THRESHOLD}-character threshold that hangs a Windows "
              f"process inside CreateProcessW the first time it starts a child "
              f"of its own -- and this scanner is about to spawn `git`. Refusing "
              f"to run rather than hang. Shorten ${var} (e.g. a shorter "
              f"X4_TEST_SANDBOX, or unset it) before invoking the identifier scan.")
        return 2
    _anchor_to_repo_root()
    if "--selftest" in sys.argv:
        return selftest()
    # --history <range>: scan COMMITS instead of the tree. See scan_history().
    hist = None
    if "--history" in sys.argv:
        i = sys.argv.index("--history")
        if i + 1 >= len(sys.argv):
            print("::error::--history needs a rev range, e.g. --history v3.0.0..HEAD")
            return 2
        hist = sys.argv[i + 1]
    try:
        tracked, untracked = population()
        banned, notes = forbidden_tokens()
    except RuntimeError as exc:
        print(f"::error::cannot run the identifier scan: {exc}")
        return 2

    walk_unreadable: list[Path] = []
    ids = derived_profile_ids(walk_unreadable)
    notes.append(f"{len(ids)} X4 profile id(s) derived on this machine (banned bare; never "
                 f"printed){'' if ids else ' -- none here, so a bare id cannot be recognised'}")
    notes.append(profile_walk_note(walk_unreadable))
    for n in notes:
        print(f"  {n}")

    if hist is not None:
        if not banned:
            print("::error::no identifiers could be derived, so a history "
                  "scan proves nothing. Refusing rather than reporting a "
                  "vacuous pass.")
            return 2
        rc = scan_history(hist, banned, ids)
        return _partial_verdict(walk_unreadable) if rc == 0 and walk_unreadable else rc

    files = merged_population(tracked, untracked)
    if not files:
        print("::error::git reported no files at all — the scan population is "
              "empty, so a clean result would prove nothing.")
        return 2

    # A depth-1 checkout yields ONE commit, hence almost no tokens, hence a scan
    # that passes without checking anything. Say so rather than report success:
    # this workflow must use actions/checkout with fetch-depth: 0.
    depth = len(_git("log", "--format=%H").splitlines())
    print(f"  scanning {len(tracked)} tracked + {len(untracked)} untracked "
          f"file(s) against {len(banned)} identifier(s), derived from "
          f"{depth} commit(s)")
    if depth <= 1 and not os.environ.get("EXTRA_FORBIDDEN", "").strip():
        print("::error::only one commit is visible, so the identifier list is "
              "derived from almost nothing and this scan proves nothing. "
              "Use actions/checkout with fetch-depth: 0.")
        return 2
    if not banned:
        # REFUSE, do not pass. This sat ABOVE the account-pattern scan, so a fork whose
        # only committer appears in LICENSE yielded an empty token list and a GREEN exit
        # -- while a real profile id or absolute user path sailed through untested. The
        # depth-1 branch a few lines up already returns 2 for exactly this reason: a run
        # that checked nothing must never look like a run that found nothing.
        print("::error::no identifiers could be derived, so the token scan proves "
              "nothing. Refusing rather than reporting a vacuous pass.")
        return 2

    lowered = [t.lower() for t in banned]
    found = 0
    unreadable = []
    for rel in files:
        path = Path(rel)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            # COUNTED AND NAMED, never silently dropped. This was a bare
            # `continue`, and the verdict below reported `len(files)` -- which
            # INCLUDES every file that was never opened. A scan that could not
            # read a file was indistinguishable from one that read it and found
            # nothing, in the tool whose whole job is proving a negative.
            #
            # The HISTORY mode in this same file already set the opposite standard
            # for the same class: it counts binary diffs and says so. MEASURED on
            # this repo today: 272 tracked, 0 unreadable -- so the denominator is
            # honest right now and this costs nothing. It is one submodule or one
            # lock away from not being (CLAUDE.md #23: a recorded cost of zero is
            # where a wrong denominator hides).
            unreadable.append((rel, exc.__class__.__name__))
            continue
        for i, line in enumerate(text.splitlines(), 1):
            low = line.lower()
            if any(t in low for t in lowered):
                # path:line ONLY. Never the line, never the token -- CI logs are
                # public, and echoing the catch publishes what we are suppressing.
                print(f"::error file={rel},line={i}::a contributor identifier "
                      f"appears here; replace it with a generic description")
                found += 1
                continue        # one report per line; the fix is the same either way
            what = account_match(line)
            if not what and profile_id_match(line, ids):
                what = "an X4 profile id (derived on this machine)"
            if what:
                print(f"::error file={rel},line={i}::{what} appears here; "
                      f"replace it with a placeholder")
                found += 1

    if found:
        print(f"::error::{found} line(s) contain a contributor identifier.")
        return 1
    # THE DENOMINATOR IS WHAT WAS READ, not what was listed.
    scanned = len(files) - len(unreadable)
    if unreadable:
        print(f"::error::{len(unreadable)} of {len(files)} file(s) could not be read, "
              f"so this scan cannot say they are clean. Refusing to report a "
              f"negative over files nobody opened.")
        for rel, why in unreadable[:8]:
            print(f"      {rel} ({why})")
        if len(unreadable) > 8:
            print(f"      ... and {len(unreadable) - 8} more NOT LISTED")
        return 2
    if walk_unreadable:
        return _partial_verdict(walk_unreadable)
    print(f"clean - no contributor identifiers in {scanned} file(s) READ "
          f"({len(untracked)} of them not yet tracked).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
