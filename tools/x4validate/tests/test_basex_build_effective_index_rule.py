"""x4eff holds the document the ENGINE loads for a ship file a mod copied.

When the last effective index entry for a ship macro names a mod's own copy, the engine
opens that copy and never opens the plain path, so no plain-path diff applies
(`_merge.build_effective(index_roots=...)`, BLIND-SPOTS F383). A builder that ignores the
index writes the game's node, the copy and every plain-path edit into one document.
"""
from __future__ import annotations

import json

import pytest
from lxml import etree

from test_basex_build_effective_refuses_empty_reference import builder  # noqa: F401  (fixture)
from test_effective_index import NESTED, REL, _hulls, _w, _world
from x4validate import _merge


@pytest.fixture
def build(builder, tmp_path, monkeypatch):  # noqa: F811
    def run(**world):
        _merge.EffectiveIndex.clear()
        ref, *mods = _world(tmp_path, **world)
        _w(ref / "libraries" / "wares.xml", "<wares/>")
        monkeypatch.setattr(builder, "installed_in_load_order", lambda config: list(mods))
        tree = tmp_path / "_eff" / "tree"
        rc = builder.main(["--out", str(tree), "--reference", str(ref)])
        manifest = json.loads((tree.parent / "effective-manifest.json").read_text(encoding="utf-8"))
        return rc, tree, manifest
    yield run
    _merge.EffectiveIndex.clear()


def test_a_copied_ship_macro_is_written_as_the_copiers_document(build, capsys):
    rc, tree, manifest = build()
    assert rc == 0, manifest["failures"]
    # The copy (hull 2) with its nested patch (9). Not the game's node, not b_patch's 7.
    assert _hulls(etree.parse(str(tree / REL))) == ["9"]
    assert manifest["never_opened"] == [f"{REL}: b_patch:diff(unopened:index)"]
    assert manifest["counts"]["never_opened"] == 1
    assert "never opens" in capsys.readouterr().out


def test_a_nested_patch_the_engine_never_opens_is_named_not_written(build):
    """No index entry for the copy: it merges at the plain path, and the engine opens no
    nested patch of it. That is an absence the engine shares, named in the manifest."""
    rc, tree, manifest = build(copier_index=None)
    assert rc == 3
    assert not (tree / NESTED).exists()
    assert manifest["never_opened"] == [f"{NESTED}: c_nest:diff(unopened:index)"]
    assert len(manifest["failures"]) == 1
    assert manifest["failures"][0].startswith(f"{NESTED}: no effective tree (the engine never opens")
    assert _hulls(etree.parse(str(tree / REL))) == ["1", "2"]   # the game's node, then the copy
