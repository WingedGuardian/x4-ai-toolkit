"""check-reference-version.sh: silence means the builds agree, never that nothing was compared."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts"))
from gitbash import find_bash  # noqa: E402

HOOK = REPO / ".claude" / "hooks" / "check-reference-version.sh"
NO_ID = "Re-unpacked on 2026-01-02; the Steam build id could not be determined (no appmanifest). reference/ is read-only."


@pytest.fixture
def report(tmp_path):
    """report(sentinel text or None, detached build id or None) -> what the session is told; build 200 is installed."""
    reference, toolkit, manifest = tmp_path / "reference", tmp_path / "toolkit", tmp_path / "manifest.acf"
    reference.mkdir()
    (toolkit / ".claude").mkdir(parents=True)
    manifest.write_bytes(b'"AppState"\n{\n\t"buildid"\t\t"200"\n}\n')

    def run(sentinel, detached=None):
        for path, text in ((reference / ".unpacked-and-locked", sentinel),
                           (toolkit / ".claude" / ".reference-buildid", detached)):
            if text is not None:
                path.write_text(text, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("X4_")}
        env.update(X4_TOOLKIT=str(toolkit), X4_REFERENCE=str(reference), X4_APPMANIFEST=str(manifest),
                   X4_CONFIG="/nonexistent")
        done = subprocess.run([find_bash(), str(HOOK)], capture_output=True, text=True, encoding="utf-8", env=env,
                              timeout=60)
        assert done.returncode == 0, done.stderr
        return done.stdout
    return run


def test_an_unpack_that_recorded_no_build_id_is_disclosed(report):
    out = report(NO_ID)
    assert "CANNOT DETERMINE" in out and "200" in out and "did NOT run" in out


@pytest.mark.parametrize("sentinel,detached", [
    ("Re-unpacked from X4 (steam buildid 200) on 2026-01-02.", None),   # the builds agree
    (NO_ID, "200"),                                                      # the documented fallback agrees
    (None, None),                                                        # nothing was unpacked here
])
def test_the_hook_stays_silent_when_there_is_nothing_to_say(report, sentinel, detached):
    assert report(sentinel, detached) == ""


def test_an_older_unpack_is_still_reported(report):
    assert "unpacked from build 100" in report("Re-unpacked from X4 (steam buildid 100) on 2026-01-02.")
