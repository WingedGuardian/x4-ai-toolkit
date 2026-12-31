"""scripts/rehearse-update.py: how it numbers the candidate, and that a finding cannot pass. The cases run on CI."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/rehearse-update.py"
_spec = importlib.util.spec_from_file_location("rehearse_update", SCRIPT)
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)


def _tree(root, version, heading):
    for name, line in R.VERSION_FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("[project]\n" * name.endswith("pyproject.toml") + "# first" + "\n" * 2
                                 + line.format(version).lstrip("\n") + "\n", encoding="utf-8")
    (root / "CHANGELOG.md").write_text(f"# Changelog\n\n{heading}\n\n- text\n\n## v4.4.0 - x\n", encoding="utf-8")
    return root


@pytest.mark.parametrize("tree,heading,version,headings", [
    ("4.4.1", "## Unreleased", "4.4.2", 2),                 # between releases: the section becomes the release
    ("4.4.1", "## v4.4.1 - 2026-12-30", "4.4.2", 3),        # right after a release: a new heading above it
    ("4.4.10", "## v4.4.10 - 2027-01-01", "4.4.10", 2),     # a release commit already has its number
    ("4.4.10", "## Unreleased", "4.4.10", 2),               # work that was added before that release came out
])
def test_the_candidate_is_always_newer_than_the_release(tmp_path, tree, heading, version, headings):
    root = _tree(tmp_path, tree, heading)
    before = (root / "CHANGELOG.md").read_bytes()
    assert R.set_version(root, "4.4.1") == version
    assert all(line.format(version).strip() in (root / name).read_text(encoding="utf-8") for name, line in R.VERSION_FILES.items())
    found = [line for line in (root / "CHANGELOG.md").read_text(encoding="utf-8").splitlines() if line.startswith("## ")]
    assert len(found) == headings and found[0].startswith(f"## v{version} ")
    assert heading.startswith(f"## v{version} ") == ((root / "CHANGELOG.md").read_bytes() == before)


def _release(tag, digest="sha256:0", **kw):
    return {"tag_name": tag, "draft": False, "prerelease": False,
            "assets": [{"name": f"{R.NAME}-{tag}.zip", "digest": digest}], **kw}


def test_the_newest_release_with_a_complete_zip_is_picked():
    ready = [_release("v4.4.1"), _release("v4.4.10"), _release("v4.4.9")]
    assert R.pick(ready)[0] == "v4.4.10"
    not_yet = [_release("v5.0.0", assets=[]), _release("v5.0.1", digest=None), _release("v5.0.2", draft=True),
               _release("v5.0.3", prerelease=True)]
    assert R.pick(not_yet + ready)[0] == "v4.4.10"
    with pytest.raises(RuntimeError, match="no published release"):
        R.pick(not_yet)


def test_a_step_that_hangs_ends_the_case_and_leaves_its_output(tmp_path):
    with pytest.raises(R.Failed, match="step did not end within 3 s"):
        R.run([sys.executable, "-c", "import time; print('here', flush=True); time.sleep(60)"], tmp_path,
              tmp_path / "step.log", timeout=3)
    assert "here" in (tmp_path / "step.log").read_text(encoding="utf-8")


def test_a_version_that_is_stated_twice_or_not_at_all_stops_the_rehearsal(tmp_path):
    root = _tree(tmp_path, "4.4.1", "## Unreleased")
    (root / "tools/x4validate/uv.lock").write_text("nothing", encoding="utf-8")
    with pytest.raises(RuntimeError, match="uv.lock"):
        R.set_version(root, "4.4.1")


def test_a_check_that_fails_ends_the_case():
    with pytest.raises(R.Failed, match="kept .*README"):
        R.need(False, "the files are kept", ["README.md"])


def test_a_command_that_fails_ends_the_case_and_leaves_its_output(tmp_path):
    with pytest.raises(R.Failed, match="step returned 3"):
        R.run([sys.executable, "-c", "print('why'); raise SystemExit(3)"], tmp_path, tmp_path / "step.log")
    assert "why" in (tmp_path / "step.log").read_text(encoding="utf-8")


def test_a_refused_update_names_the_health_check_that_failed(tmp_path):
    report = "x" * 5000 + chr(92) + "n   FAIL  claude.wiring  no guard" + chr(92) + "n" + "y" * 5000
    with pytest.raises(R.Failed, match=r"FAIL  claude.wiring  no guard$"):
        R.run([sys.executable, "-c", f"print({report!r}); raise SystemExit(1)"], tmp_path, tmp_path / "apply.log")


def test_an_unknown_case_is_refused(tmp_path):
    done = subprocess.run([sys.executable, "-B", str(SCRIPT), "--work", str(tmp_path / "w"), "update-seperate"],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert done.returncode == 2 and "unknown case" in done.stderr and not (tmp_path / "w").exists()
