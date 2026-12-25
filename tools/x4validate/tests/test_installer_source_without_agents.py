"""An install that landed no agent has no guards, and is not a complete install.

`cp -r toolkit/* somewhere` leaves out every folder whose name starts with a dot. Installing from such a copy put no
agent files and no guards in place, and still ended "install complete" with exit 0.
"""
from __future__ import annotations

import pytest

from test_install_over_existing import _agent_source, _fresh, _install, _ok

pytestmark = pytest.mark.usefixtures("drop_tmp_path_on_pass")
INSTALLERS = pytest.mark.parametrize("installer", ["sh", "ps1", "ps51"])
DOT_FOLDERS = (".claude", ".codex", ".agents", ".opencode")


@INSTALLERS
@pytest.mark.parametrize("in_place", [False, True], ids=["copied", "in-place"])
def test_a_source_without_its_dot_folders_is_an_incomplete_install(installer, in_place, tmp_path):
    src = _agent_source(tmp_path)
    for name in DOT_FOLDERS:
        (src / name).rename(tmp_path / ("left" + name))
    dest = _fresh(tmp_path)
    r = _install(installer, tmp_path, src if in_place else dest, source=src)
    assert r.returncode == 1, _ok(r)
    out = r.stdout + r.stderr
    assert "install INCOMPLETE" in out and "install complete" not in out, _ok(r)
    failed = [line for line in out.splitlines() if "failed:" in line and "no agent was installed" in line]
    assert failed and all(name in failed[0] for name in DOT_FOLDERS), _ok(r)
