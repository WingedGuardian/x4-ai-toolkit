"""The X4 test-context marker and the pre-launch check that reads it.

The temporary changes themselves are made and restored by `_x4testdeploy.Deployment`
on the shared core's journal (`test_context`), which merges other sessions' edits back.
"""
from __future__ import annotations

import json
from pathlib import Path

from ._livepersistence import _route

MARKER = "test-context.json"


class ContextRefused(ValueError):
    """The test context is stale, ambiguous, or needs recovery."""


def _exists(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False  # silent-ok: absence IS the answer this predicate gives
    return True


def _json(path):
    return json.loads(_route(path).read_text(encoding="utf-8"))


def check_launch(state_folder, game_root, context, *, default_folder=None):
    folders = {Path(state_folder)}
    if default_folder is not None:
        folders.add(Path(default_folder))
    markers = {folder / MARKER for folder in folders if _exists(folder / MARKER)}
    if context is None:
        if markers:
            raise ContextRefused(f"an X4 test context is still active: {sorted(markers)[0]}")
        return
    if markers != {context.marker} or context.marker.parent != state_folder:
        raise ContextRefused("test context does not match the launch state folder")
    context.verify_launch(game_root)
