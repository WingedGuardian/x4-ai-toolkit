import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from modding_harness.housekeep_budget import worker_slot  # noqa: E402


def test_session_skips_and_a_user_command_waits_for_the_worker_lock(tmp_path):
    """User ruling 2026-11-29: the automatic session run skips a busy lock quietly; a command the user runs waits for
    it (saying so), never runs beside it, and then runs."""
    import time
    config = tmp_path / "housekeep.json"
    config.write_text(json.dumps({"root": str(tmp_path)}), encoding="utf-8")
    plan = tmp_path / "plan.json"
    plan.write_text("previous plan", encoding="utf-8")
    note = tmp_path / "note.txt"
    cmd = [sys.executable, "-B", str(ROOT / "scripts/x4housekeep.py"), "--config", str(config)]
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    with worker_slot(tmp_path) as acquired:
        assert acquired
        session = subprocess.run(cmd + ["session", str(note)], **flags, capture_output=True, timeout=60)
        assert session.returncode == 0
        waiting = subprocess.Popen(cmd + ["plan", "-o", str(plan)], **flags,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            line = waiting.stderr.readline()
            assert b"a background run is active; waiting for it to finish" in line, line
            time.sleep(1.5)
            assert waiting.poll() is None
            assert plan.read_text(encoding="utf-8") == "previous plan"
        except BaseException:
            waiting.kill()
            raise
    out, err = waiting.communicate(timeout=120)
    assert waiting.returncode == 0, err
    assert plan.read_text(encoding="utf-8") != "previous plan"
    assert not note.exists()
