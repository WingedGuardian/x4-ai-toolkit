"""scripts/audit-coverage.py: a review ledger that records no reviewed line is refused, and what it leaves out is said."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "audit-coverage.py"
FILES = {"a.py": "one\ntwo\n", "b.sh": "one\n", "empty.py": "", "guard.js": "x\n", "flow.yml": "x\n"}


@pytest.fixture
def check(tmp_path):
    """check({path: (reviewed, method)}) -> the result over a repository holding FILES; other rows are NOT-READ."""
    repo = tmp_path / "repo"
    repo.mkdir()
    for name, text in FILES.items():
        (repo / name).write_bytes(text.encode())
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                                "commit", "-q", "-m", "x"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True)

    def run(rows):
        ledger = tmp_path / "ledger.tsv"
        ledger.write_text("# pinned-rev: HEAD\n" + "".join(
            "\t".join([p, str(FILES[p].count("\n")), *(str(x) for x in (rows.get(p, (0, "NOT-READ"))[0], 1,
                                                                    rows.get(p, (0, "NOT-READ"))[1])), "r"]) + "\n"
            for p in ("a.py", "b.sh", "empty.py")), encoding="utf-8")
        return subprocess.run([sys.executable, str(SCRIPT), "check", str(ledger), "--repo", str(repo)],
                              capture_output=True, text=True)
    return run


@pytest.mark.parametrize("rows", [
    {"a.py": (0, "PARTIAL"), "b.sh": (0, "PARTIAL"), "empty.py": (0, "PARTIAL")},
    {"a.py": (0, "PARTIAL"), "b.sh": (1, "FULL-READ")},
    {"empty.py": (0, "FULL-READ")},
], ids=["every-row-partial-0", "one-row-partial-0", "only-an-empty-file"])
def test_a_ledger_without_reviewed_lines_is_refused(check, rows):
    r = check(rows)
    assert r.returncode != 0 and "REFUSING" in r.stdout + r.stderr, r.stdout + r.stderr
    assert "OK " not in r.stdout


def test_TWIN_a_ledger_with_reviewed_lines_passes_and_names_what_it_does_not_cover(check):
    r = check({"a.py": (1, "PARTIAL"), "empty.py": (0, "FULL-READ")})
    assert r.returncode == 0, r.stdout + r.stderr
    left_out = next(line for line in r.stdout.splitlines() if "NOT in this population" in line)
    assert "2 " in left_out and ".js 1" in left_out and ".yml 1" in left_out, left_out
