"""Rehearse what a user does with the next release: update to it, install it by hand, start from nothing. Windows only.

The candidate is built from a commit with scripts/build-release.sh, in a throwaway clone. When that commit still carries
the version of the published release, the clone alone gets the next patch number. The published release is looked up on
GitHub, and its zip must have the hash GitHub states. The installs and the invented game folder are under --work; outside
it only uv's download cache is used, and the installer moves the Python environments it replaces to the Recycle Bin.

Not covered: finding the game folder, setting X4_TOOLKIT (--no-env is used), and the updater's real download.

Cases:
  update-separate   the INSTALLED release updates itself to the candidate, then rolls back; every file is compared with
                    a fresh install of the candidate, and after the rollback with the state before
  update-in-place   the same, in a folder that also holds agent/, docs/ and .github/ of the old zip (issue #67)
  update-edited     the same, with a key and a hook of the user's own in .claude/settings.json
  hand-bash, hand-pwsh, hand-powershell
                    the candidate's own installer over the release (custom paths, an environment file held open; every
                    file compared with a fresh install), and twice into a mod's folder that has its own README.md, LICENSE and .gitignore
  clean             a first install under an empty home folder; every console tool starts, x4doctor finds no fault

usage: python scripts/rehearse-update.py --work DIR [--from vX.Y.Z] [--commit REF] [CASE ...]
Exit: 0 every case passed, 1 a case failed, 2 the rehearsal could not be prepared.
GH_TOKEN is used for the GitHub requests when it is set.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
import traceback
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "WingedGuardian/x4-ai-toolkit"
NAME = "X4.Foundations.AI.Assistant.Toolkit"
API = f"https://api.github.com/repos/{REPO}/"
CASES = ("update-separate", "update-in-place", "update-edited", "hand-bash", "hand-pwsh", "hand-powershell", "clean")
VERSION_FILES = {                       # every place a release commit writes its version
    "tools/x4validate/pyproject.toml": '\nversion = "{}"',
    "tools/x4validate/uv.lock": 'name = "x4validate"\nversion = "{}"',
    "tools/x4validate/x4validate/__init__.py": '__version__ = "{}"',
}


class Failed(Exception):
    """A case found something a user would run into."""


def need(ok, what, detail="") -> None:
    if not ok:
        raise Failed(f"{what} [{detail}]" if detail != "" else what)
    print(f"  ok    {what}", flush=True)


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def bash() -> str:
    """Git's bash: a bare `bash` on Windows can be the WSL launcher."""
    git = shutil.which("git")
    for folder in Path(git).resolve().parents if git else ():
        if (folder / "bin/bash.exe").is_file():
            return str(folder / "bin/bash.exe")
    raise RuntimeError("Git for Windows' bash.exe was not found")


def run(args, cwd, log, *, env=None, ok=True, timeout=900):
    errors = Path(log).with_suffix(".err.log")
    with open(log, "wb") as out, open(errors, "wb") as err:     # files, so that a step that hangs leaves its output
        try:
            done = subprocess.run([a.as_posix() if isinstance(a, Path) else str(a) for a in args], cwd=cwd, env=env,
                                  stdout=out, stderr=err, stdin=subprocess.DEVNULL, timeout=timeout,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise Failed(f"{Path(log).stem} did not end within {timeout} s") from None
    done.stdout, done.stderr = (Path(p).read_bytes().decode("utf-8", "replace").replace("\r\n", "\n") for p in (log, errors))
    if ok and done.returncode:
        said = (done.stdout + done.stderr).replace("\\n", "\n")     # the updater reports the health check inside JSON
        reasons = "\n".join(dict.fromkeys(line.strip()[:400] for line in said.splitlines() if "FAIL" in line))
        raise Failed(f"{Path(log).stem} returned {done.returncode}:\n{reasons or said[-3500:]}")
    return done


# ------------------------------------------------------------------------------------------------------------ the two zips
def _get(url, accept="application/vnd.github+json") -> bytes:
    headers = {"Accept": accept, "User-Agent": "x4-toolkit-update-rehearsal"}
    if os.environ.get("GH_TOKEN") and url.startswith(API):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    for wait in (5, 20, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as answer:
                return answer.read()
        except OSError:                                     # URLError, HTTPError and timeouts are all OSError
            if wait is None:
                raise
            time.sleep(wait)


def published(work, tag) -> dict:
    releases = [json.loads(_get(API + f"releases/tags/{tag}"))] if tag else json.loads(_get(API + "releases?per_page=30"))
    tag, asset = pick(releases)
    path = work / asset["name"]
    if not path.is_file():
        path.write_bytes(_get(asset["browser_download_url"], "application/octet-stream"))
    if "sha256:" + sha(path) != asset["digest"]:
        raise RuntimeError(f"{path.name} does not have the hash GitHub states")
    return {"version": tag[1:], "commit": json.loads(_get(API + "commits/" + tag))["sha"], "zip": path}


def pick(releases) -> tuple:
    """The newest release users can get. One whose zip is still being uploaded is not that yet."""
    ready = [(r["tag_name"], a) for r in releases if not r["draft"] and not r["prerelease"]
             and re.fullmatch(r"v\d+\.\d+\.\d+", r["tag_name"])
             for a in r["assets"] if a["name"] == f"{NAME}-{r['tag_name']}.zip" and a.get("digest")]
    if not ready:
        raise RuntimeError("GitHub lists no published release with a zip and its hash")
    return max(ready, key=lambda found: _number(found[0][1:]))


def _next_patch(version) -> str:
    major, minor, patch = version.split(".")
    return f"{major}.{minor}.{int(patch) + 1}"


def _number(version) -> tuple:
    return tuple(int(part) for part in version.split("."))


def set_version(clone, old) -> str:
    """The candidate's version. A tree that is not newer than the release gets a new number; build-release.sh wants a
    dated heading for it on top of the changelog, which a tree between releases does not have."""
    project = clone / "tools/x4validate/pyproject.toml"
    now = tomllib.loads(project.read_text(encoding="utf-8"))["project"]["version"]
    new = now if _number(now) > _number(old) else _next_patch(old)
    for name, line in VERSION_FILES.items() if new != now else ():
        text = (clone / name).read_bytes().decode("utf-8").replace("\r\n", "\n")
        if text.count(line.format(now)) != 1:
            raise RuntimeError(f"{name} does not state version {now} exactly once")
        (clone / name).write_bytes(text.replace(line.format(now), line.format(new)).encode("utf-8"))
    changelog = clone / "CHANGELOG.md"
    text = changelog.read_bytes().decode("utf-8").replace("\r\n", "\n")
    heading = f"## v{new} \u2014 {time.strftime('%Y-%m-%d')}\n"
    first = re.search(r"^## .*\n", text, re.M)
    if first[0].startswith(f"## v{new} "):
        return new
    text = text[:first.start()] + heading + text[first.end() if first[0].strip() == "## Unreleased" else first.start():]
    changelog.write_bytes(text.encode("utf-8"))
    return new


def candidate(work, commit, old) -> dict:
    clone = work / "candidate"

    def git(*args):
        own = ("-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", "-c", f"core.hooksPath={work / 'none'}")
        return run(["git", *own, *args], clone, work / f"git-{args[0]}.log").stdout.strip()
    source = run(["git", "rev-parse", "--verify", commit + "^{commit}"], ROOT, work / "commit.log").stdout.strip()
    clone.mkdir()
    git("init", "-q")
    git("fetch", "-q", "--no-tags", "--depth=1", ROOT.as_uri(), source)
    git("checkout", "-q", "-b", "candidate", "FETCH_HEAD")
    git("config", "user.name", "Update rehearsal")
    git("config", "user.email", "rehearsal@example.invalid")
    version = set_version(clone, old)
    if git("status", "--porcelain"):
        git("commit", "-q", "-a", "-m", "Rehearsal only")
    git("tag", "-a", "v" + version, "-m", "Rehearsal only")
    run([bash(), "scripts/build-release.sh", "v" + version], clone, work / "build.log")
    return {"version": version, "commit": git("rev-parse", "HEAD"), "zip": clone / f"dist/{NAME}-v{version}.zip"}


# ------------------------------------------------------------------------------------------------------------- one case
class Case:
    """An invented game, an empty profile and home, and both zips unpacked."""

    def __init__(self, work, name, old, new):
        self.old, self.new, self.dir = old, new, work / name
        self.dir.mkdir()
        self.game, self.profile = self.dir / "game", self.dir / "profile"
        for folder in (self.game / "extensions", self.profile, *(self.dir / n for n in ("tmp", "home", "claude", "codex"))):
            folder.mkdir(parents=True)
        (self.game / "01.cat").write_bytes(b"")
        self.source = {}
        for which, release in (("old", old), ("new", new)):
            with zipfile.ZipFile(release["zip"]) as z:
                stated = z.read("X4AI/BUILD-INFO").decode()
                if stated != f"version={release['version']}\ncommit={release['commit']}\n":
                    raise RuntimeError(f"{release['zip'].name} states {stated!r}")
                z.extractall(self.dir / ("zip-" + which))
            self.source[which] = self.dir / ("zip-" + which) / "X4AI"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("X4_", "MODDING_HARNESS_"))
                    and k not in ("CLAUDE_PROJECT_DIR", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "XRCATTOOL", "GH_TOKEN")}
        self.env.update({
            "CLAUDE_CONFIG_DIR": str(self.dir / "claude"), "CODEX_HOME": str(self.dir / "codex"),
            "TEMP": str(self.dir / "tmp"), "TMP": str(self.dir / "tmp"), "PYTHONDONTWRITEBYTECODE": "1",
            "MODDING_HARNESS_UPDATES_DIR": str(self.dir / "updates")})

    def run(self, label, args, cwd, **kw):
        print(f"  ..    {label}", flush=True)
        return run(args, cwd, self.dir / (label + ".log"), env=self.env, **kw)

    def install(self, label, which, dest, *extra, shell="bash", ok=True, agents="all"):
        """The game and the profile are always named, so that no real folder of this machine can be found instead."""
        options = ["--method", "separate", "--toolkit", dest, "--game", self.game, "--profile", self.profile,
                   "--agent", agents, "--no-env", "--yes", *extra]
        if shell == "bash":
            command = [bash(), "./install.sh"]
        else:
            names = {"--no-env": "-NoEnv", "--over-existing": "-OverExisting"}
            options = [names.get(o, "-" + o[2:].capitalize()) if str(o).startswith("--") else o for o in options]
            command = [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.source[which] / "install.ps1")]
        return self.run(label, [*command, *options], self.source[which], ok=ok)

    def like_a_fresh_install(self, dest, agents="all", *, besides=()):
        """No file missing, left over or old. A file that names the install's own folder is compared without it, and the
        two that list this machine's folders are left to x4doctor."""
        fresh = self.dir.parent / ("fresh-" + agents.replace(",", "-"))
        if not (fresh / "installed").is_dir():              # made once, by the first case that needs it
            first = Case(self.dir.parent, fresh.name, self.old, self.new)
            first.install("install", "new", fresh / "installed", "--reference", fresh / "reference",
                          "--extensions", first.game / "extensions", agents=agents)

        def content(root, name):
            raw = (root / name).read_bytes()
            for form in (root.as_posix(), str(root), str(root).replace("\\", "\\\\")):
                raw = raw.replace(form.encode(), b"<install>")
            return raw
        want, have = tree(fresh / "installed"), tree(dest)
        ours = {n for n in have if n not in besides and n.split("/")[0] not in besides}
        need(not set(want) - set(have), "no file of the candidate is missing", sorted(set(want) - set(have))[:20])
        need(not ours - set(want), "nothing of the old release is left over", sorted(ours - set(want))[:20])
        lists = ("x4-paths.env", ".opencode/opencode.jsonc")
        old = [n for n in want if n in ours and n not in lists and want[n] != have[n]
               and content(fresh / "installed", n) != content(dest, n)]
        need(not old, f"all {len(want)} files are as in a fresh install", old[:20])
        self.healthy(dest, agents)

    def healthy(self, dest, agents="all") -> None:
        done = self.run("x4doctor", [sys.executable, "-B", dest / "scripts/x4doctor.py", "--json"], dest, ok=False)
        rows = {row["id"]: row for row in json.loads(done.stdout)["checks"]}
        faults = [f"{r['id']}: {r['detail']}" for r in rows.values() if r["status"] == "FAIL"]
        need(not faults, f"x4doctor finds no fault in {len(rows)} checks", faults)
        proof = [i for i in rows if i in ("roots.agree", "x4lock", "claude.wiring", "codex.pretooluse", "opencode.config")
                 or i.startswith("guards.selftest")]
        proof = [i for i in proof if agents == "all" or rows[i]["target"] in ("all", *agents.split(","))]
        unproven = [f"{i}: {rows[i]['status']} {rows[i]['detail']}" for i in proof if rows[i]["status"] != "OK"]
        need(len(proof) >= 5 and not unproven, f"the guards are proven to work ({', '.join(proof)})", unproven or proof)

    def nothing_outside(self):
        need({p.name for p in self.game.rglob("*")} == {"01.cat", "extensions"} and not any(self.profile.iterdir()),
             "nothing is written into the game or profile folder")


def tree(root) -> dict:
    skip = {".venv", "__pycache__", ".modding-agent-harness"}
    return {p.relative_to(root).as_posix(): sha(p) for p in root.rglob("*")
            if p.is_file() and not skip.intersection(p.relative_to(root).parts)}


def update(case, layout) -> None:
    """In a process of its own (see main): it imports the installed release's updater."""
    old, new, install = case.old, case.new, case.dir / "installed"
    agents = "claude,codex" if layout == "edited" else "all"        # `all` is what the installer does by default
    case.install("install-release", "old", install, "--reference", case.dir / "reference",
                 "--extensions", case.game / "extensions", agents=agents)
    (install / "X4-NOTES.md").write_text("The user's own notes.\n", encoding="utf-8")
    extra = ("agent", "docs", ".github") if layout == "in-place" else ()
    for name in extra:
        shutil.copytree(case.source["old"] / name, install / name)
    case.nothing_outside()
    settings = install / ".claude/settings.json"
    own = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo the user's own hook"}]}
    if layout == "edited":
        edited = json.loads(settings.read_bytes())
        edited["ownKey"] = "kept"
        edited["hooks"]["PostToolUse"].append(own)
        settings.write_text(json.dumps(edited, indent=2), encoding="utf-8")

    os.environ.clear()
    os.environ.update(case.env)
    sys.path.insert(0, str(install / "tools/x4_harness"))
    import x4_update
    import x4_upgrade_render
    need(x4_update.installed_version(install) == old["version"], f"the install is {old['version']}")
    x4_update.precheck(install, x4_update.policy(install))
    urls = {r["version"]: f"https://github.com/{REPO}/releases/download/v{r['version']}/{NAME}-v{r['version']}.zip"
            for r in (old, new)}

    def asset(release):
        return {"name": f"{NAME}-v{release['version']}.zip", "size": release["zip"].stat().st_size,
                "digest": "sha256:" + sha(release["zip"]), "browser_download_url": urls[release["version"]]}

    def answers(url, limit=0, accept="", stream_to=None):
        """GitHub's answers, as they will be once the candidate is the newest release."""
        if url == API + "releases/latest":
            return json.dumps({"tag_name": "v" + new["version"], "draft": False, "prerelease": False,
                               "assets": [asset(new)]}).encode()
        if url == API + "commits/v" + new["version"]:
            return json.dumps({"sha": new["commit"]}).encode()
        if url == API + "releases/tags/v" + old["version"]:
            return json.dumps({"tag_name": "v" + old["version"], "assets": [asset(old)]}).encode()
        for release in (old, new):
            if url == urls[release["version"]] and stream_to is not None:
                with release["zip"].open("rb") as source:
                    shutil.copyfileobj(source, stream_to)
                return sha(release["zip"]), release["zip"].stat().st_size
        raise RuntimeError("the updater asked for something this rehearsal does not know: " + url)

    before = tree(install)
    stage = x4_update.stage(install, candidate_preparer=x4_upgrade_render.prepare, http=answers)
    need((stage["from_version"], stage["to_version"]) == (old["version"], new["version"]), "the new version is found")
    need(not stage["application_authorized"] and tree(install) == before, "preparing the update changes nothing")

    bundle = Path(stage["bundle"])
    review = json.loads((bundle / "complete.json").read_bytes())
    merged = {".claude/settings.json": "merged-settings.json", ".codex/hooks.json": "merged-codex-hooks.json"}
    proposed = {name: json.loads((bundle / merged[name]).read_bytes()) for name in review["merged_settings_hashes"]}
    asked = [f["path"] for f in review["plan"]["files"]
             if f["action"] == "preserve_collision" and f["path"] not in merged]
    token, filled = b"{{TOOLKIT}}", b"$env:X4_TOOLKIT"
    touched = [n for n in asked if (install / n).read_bytes() != (case.source["old"] / n).read_bytes().replace(token, filled)]
    need(not touched, "the user is asked about no file that differs from the release", touched)
    print(f"  note  asked about {len(asked)} file(s) nobody edited: {asked}", flush=True)
    choices = case.dir / "choices.json"
    choices.write_text(json.dumps({**dict.fromkeys(asked, "candidate"), **dict.fromkeys(proposed, "merged_settings")}),
                       encoding="utf-8")
    app = install / "tools/agent-harness.py"
    result = json.loads(case.run("apply", [
        sys.executable, "-B", app, "update-apply", "--installed-root", install, "--bundle", stage["bundle"],
        "--review-sha256", stage["review_sha256"], "--choices", choices, "--accept-guard-changes", "--quiescent"],
        install).stdout)
    need(result["ok"] and result["operation"], "the update is applied", result if not result["ok"] else "")
    need(x4_update.release.build_info(install) == {"version": new["version"], "commit": new["commit"]},
         f"the install is {new['version']}")
    changed = [n for n in ("x4-paths.env", "X4-NOTES.md") if sha(install / n) != before[n]]
    need(not changed, "the user's configuration and notes are kept", changed)
    need(all(json.loads((install / n).read_bytes()) == want for n, want in proposed.items()),
         "the hook settings are the proposed ones")
    if layout == "edited":
        now = json.loads(settings.read_bytes())
        need(now.get("ownKey") == "kept" and now["hooks"]["PostToolUse"].count(own) == 1, "the user's own key and hook are kept")

    # An update leaves the agent mailbox out, because a rollback could not remove it; a user then adds it like this.
    need(not (install / ".mcp.json").exists(), "the update registers no program that a rollback would leave behind")
    plain = tree(install)
    case.run("mailbox-setup", [bash(), "-c", "python tools/agent-mailbox.py setup"], install)     # what a session is told
    case.like_a_fresh_install(install, agents, besides={"X4-NOTES.md", *extra, *proposed})
    case.run("mailbox-remove", [sys.executable, "-B", "tools/agent-mailbox.py", "remove"], install)
    need(tree(install) == plain, "taking the mailbox out again restores every file")
    spec = importlib.util.spec_from_file_location("candidate_layout", case.source["new"] / "tools/x4validate/tests/_layout.py")
    sys.modules.setdefault("pytest", type(sys)("pytest"))       # _layout imports it for its skips, unused here
    layout_of = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(layout_of)
    need(set(layout_of.left_behind(install)) == set(extra), "folders the update leaves alone are noted as old")

    json.loads(case.run("rollback", [sys.executable, "-B", app, "upgrade-rollback", result["operation"],
                                     "--installed-root", install, "--quiescent"], install).stdout)
    restored = tree(install)
    need(restored == before, f"the rollback restores all {len(before)} files",
         sorted(n for n in {*restored, *before} if restored.get(n) != before.get(n))[:20])
    need(not layout_of.left_behind(install), "the note is gone after the rollback")
    x4_update.precheck(install, x4_update.policy(install))
    print("  ok    the restored release passes its own check, with no further step", flush=True)


def by_hand(case, shell) -> None:
    source, dest = case.source["new"], case.dir / "upgraded"

    def config():
        lines = (dest / "x4-paths.env").read_text(encoding="utf-8").splitlines()
        return {k.strip(): Path(v.strip().strip('"')) for k, v in
                (line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))}
    custom = {"X4_REFERENCE": case.dir / "my unpacked game", "X4_EXTENSIONS": case.dir / "my mods",
              "X4_DEBUGLOG": case.dir / "logs/x4.log"}
    case.install("install-release", "old", dest, "--reference", custom["X4_REFERENCE"],
                 "--extensions", custom["X4_EXTENSIONS"], shell=shell)
    env = dest / "x4-paths.env"
    env.write_bytes("".join(
        f'X4_DEBUGLOG="{custom["X4_DEBUGLOG"].as_posix()}"\n' if line.startswith("X4_DEBUGLOG=") else line + "\n"
        for line in env.read_text(encoding="utf-8").splitlines()).encode("utf-8"))
    need(custom.items() <= config().items(), "the release's configuration holds the custom paths", config())

    top = sorted(p.name for p in source.iterdir() if p.is_file() and p.name not in ("CLAUDE.md", "AGENTS.md"))
    old_top = {n: (dest / n).read_bytes() for n in top if (dest / n).is_file()}
    held = dest / "tools/x4validate/.venv/pyvenv.cfg"
    with held.open("rb"):                                   # as another program can: the old environment cannot be recycled
        done = case.install("upgrade-while-held-open", "new", dest, "--over-existing", shell=shell, ok=False)
    said = " ".join((done.stdout + done.stderr).split())
    need(done.returncode != 0 and "Recycle Bin/Trash refusal" in said and ".venv" in said,
         "a file held open stops the installer, with the reason", said[-900:])
    need("no toolkit file has been copied" in said.lower() and held.is_file()
         and all((dest / n).read_bytes() == body for n, body in old_top.items()),
         "it says that no file was copied, and none was")
    done = case.install("upgrade", "new", dest, "--over-existing", shell=shell)
    need(custom.items() <= config().items(), "the custom paths are kept", config())
    case.like_a_fresh_install(dest)
    need("KEPT and the toolkit" not in done.stdout + done.stderr, "no toolkit file is taken for the user's own")

    mod = case.dir / "my-mod"
    mod.mkdir()
    own = {"README.md": b"# My mod\n", "LICENSE": b"All rights reserved\n", ".gitignore": b"build/\n",
           "content.xml": b"<content id='m'/>\n"}
    for name, body in own.items():
        (mod / name).write_bytes(body)
    for label, extra in (("first-into-mod", ()), ("second-into-mod", ("--over-existing",))):
        done = case.install(label, "new", mod, *extra, shell=shell)
        changed = [n for n, body in own.items() if (mod / n).read_bytes() != body]
        need(not changed, f"{label}: the mod's own files are unchanged", changed)
        named = (done.stdout + done.stderr).partition("KEPT")[2]
        need(all(n in named for n in ("README.md", "LICENSE", ".gitignore")), f"{label}: the kept files are named")
        need((mod / "tools/x4validate").is_dir() and (mod / "KNOWLEDGEBASE.md").is_file(), f"{label}: the toolkit is there")
    case.nothing_outside()


def clean(case) -> None:
    dest, home = case.dir / "X4 toolkit", case.dir / "home"
    case.env.update({"USERPROFILE": str(home), "HOME": str(home), "APPDATA": str(home / "AppData/Roaming"),
                     "LOCALAPPDATA": str(home / "AppData/Local")})
    case.install("install", "new", dest, "--reference", case.dir / "reference", "--extensions", case.game / "extensions",
                 shell="powershell")
    case.nothing_outside()
    tools = tomllib.loads((dest / "tools/x4validate/pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]
    need(len(tools) >= 13, f"{len(tools)} console tools are declared")
    for tool in tools:
        done = case.run(tool, [dest / f"tools/x4validate/.venv/Scripts/{tool}.exe", "--help"], dest, ok=False, timeout=120)
        need(done.returncode == 0 and "usage" in done.stdout.lower(), f"{tool} --help", (done.stdout + done.stderr)[-600:])
    for label, args in (("x4run-status", ["x4run", "status"]), ("x4fresh-status", ["x4fresh", "status"]),
                        ("x4modlist-changed", ["x4modlist", "changed"]), ("x4compat-check", ["x4compat", "check"])):
        done = case.run(label, [dest / f"tools/x4validate/.venv/Scripts/{args[0]}.exe", *args[1:]], dest, ok=False, timeout=300)
        said = done.stdout + done.stderr
        need(said.strip() and "Traceback" not in said, f"{' '.join(args)} answers on an empty game (exit {done.returncode})", said[-900:])
    case.healthy(dest)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", type=Path, required=True, help="a new folder for everything this writes")
    ap.add_argument("--from", dest="tag", help="the published release to start from (default: the newest)")
    ap.add_argument("--commit", default="HEAD", help="the commit to rehearse (default: HEAD)")
    ap.add_argument("cases", nargs="*", metavar="CASE", help="default: all")
    args = ap.parse_args()
    unknown = set(args.cases) - set(CASES)
    if unknown:
        ap.error(f"unknown case(s) {sorted(unknown)}; there are {', '.join(CASES)}")
    if os.name != "nt":
        print("REFUSING: this rehearsal needs Windows", file=sys.stderr)
        return 2
    if "WindowsApps" in sys.executable or "WindowsApps" in str(getattr(sys, "_base_executable", "")):
        print("REFUSING: run this with a Python from python.org or uv. The Microsoft Store's Python cannot be started again "
              "under an empty home folder, so the guards would go untested", file=sys.stderr)
        return 2
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    work = args.work.resolve()
    prepared = work / "releases.json"
    if os.environ.get("X4_REHEARSAL_CASE"):                 # env-ok: set below, for the case in its own process
        old, new = ({**r, "zip": Path(r["zip"])} for r in json.loads(prepared.read_text(encoding="utf-8")))
        kind, _, what = args.cases[0].partition("-")
        try:
            case = Case(work, args.cases[0], old, new)
            {"update": update, "hand": by_hand}[kind](case, what) if what else clean(case)
        except Failed as exc:
            print(f"  FAIL  {exc}", flush=True)
            return 1
        return 0
    try:
        work.mkdir(parents=True)
        old = published(work, args.tag)
        new = candidate(work, args.commit, old["version"])
    except Exception:       # whatever it is, no case has run: exit 2, not "a case failed"
        traceback.print_exc()
        print("REFUSING: the rehearsal could not be prepared", file=sys.stderr)
        return 2
    prepared.write_text(json.dumps([old, new], default=str), encoding="utf-8")
    print(f"from {old['version']} ({old['commit'][:8]}) to {new['version']} (built from {args.commit})", flush=True)
    results = {}
    for name in args.cases or CASES:                        # one at a time: two installs share uv's hard-linked libraries
        print(f"== {name}", flush=True)
        began = time.monotonic()
        code = subprocess.run([sys.executable, "-B", __file__, "--work", str(work), name],
                              env={**os.environ, "X4_REHEARSAL_CASE": "1"}).returncode    # env-ok: see above
        results[name] = f"{'passed' if code == 0 else 'FAILED'} in {time.monotonic() - began:.0f} s"
    print("\n".join(["", *(f"{name:16} {result}" for name, result in results.items())]), flush=True)
    return int(any(result.startswith("FAILED") for result in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
