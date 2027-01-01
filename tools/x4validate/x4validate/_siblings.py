"""Library documents the game ships in SEVERAL files.

Vanilla splits the materials: `libraries/material_library.xml` holds the p1 collections,
`libraries/material_library_1.xml` every p2 collection (p2fx, p2generic, ...). A mod that
patches a p2 material from ITS `libraries/material_library.xml` is applied by the engine.

MEASURED 2026-12-21 (debug.txt, MoreAtmosphericShield): the engine opened four textures
(BShield, BGrid, OD, ODGrid) that nothing but two such ops names, and logged no
"No matching node" for them. Our merge knows one file per vpath, so both ops read
"sel matched nothing" -- a false error.

Scope, kept narrow on purpose: only the measured direction (a diff at the main file, a
node in the `_1` file) and only this document. HOW the engine joins the files (before or
after patching, what happens when a selector matches in both) is UNMEASURED, so the
effective tree is not changed; callers only stop calling such an op dead. A diff at the
`_1` file aimed at a node of the main file is UNMEASURED and stays an error.
"""
from __future__ import annotations

import copy

from . import _merge

#: main vpath -> the further files whose nodes a diff at the main vpath also reaches
SIBLINGS: dict[str, tuple[str, ...]] = {
    "libraries/material_library.xml": ("libraries/material_library_1.xml",),
}


def applied_in_sibling(diff_root, vpath: str, config: _merge.Config | None,
                       ) -> dict[int, tuple[str, _merge.AppliedOp]]:
    """{op index: (sibling vpath, verdict)} for ops that reach a node in a sibling file.

    The whole diff is applied to the sibling in document order, so an op that needs an
    earlier op of the same diff still resolves. An op that finds nothing there, or whose
    `if=` is false there, is absent. An ambiguous match IS returned: the caller must
    report it, the engine applies nothing then. Index counts elements only, as
    `_merge.apply_diff` does.
    """
    out: dict[int, tuple[str, _merge.AppliedOp]] = {}
    for sibling in SIBLINGS.get(vpath.replace("\\", "/").lstrip("/").lower(), ()):
        tree = _merge.build_effective(sibling, config).tree
        if tree is None:
            continue
        for i, a in enumerate(_merge.apply_diff(copy.deepcopy(tree), diff_root)):
            if (a.ok and not a.skipped_if) or a.ambiguous:
                out.setdefault(i, (sibling, a))
    return out
