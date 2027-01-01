"""Vanilla keeps the p2 materials in material_library_1.xml.

MEASURED (debug.txt, MoreAtmosphericShield): the engine applies ops of a mod's
`libraries/material_library.xml` to p2 materials. The checker called them errors.
"""
from __future__ import annotations

import pytest
from lxml import etree

from x4validate import _check, _merge, _siblings

MAIN = "libraries/material_library.xml"
ONE = "libraries/material_library_1.xml"


@pytest.fixture
def config(tmp_path):
    lib = tmp_path / "ref" / "libraries"
    lib.mkdir(parents=True)
    lib.joinpath("material_library.xml").write_text(
        "<materiallibrary><collection name='p1'><material name='a' shader='s'/></collection>"
        "</materiallibrary>", encoding="utf-8")
    lib.joinpath("material_library_1.xml").write_text(
        "<materiallibrary><collection name='p2fx'><material name='b' shader='s'/>"
        "<material name='twin'/><material name='twin'/></collection></materiallibrary>",
        encoding="utf-8")
    return _merge.Config(reference=tmp_path / "ref", include_packed_dlc=False)


def run(config, ops, vpath=MAIN):
    report = _check.Report()
    tree = _merge.build_effective(vpath, config).tree
    before = etree.tostring(tree)
    _check._check_ops(etree.fromstring(f"<diff>{ops}</diff>"), tree, vpath, report, config)
    assert etree.tostring(tree) == before  # the caller's tree is never touched
    return [(f.severity, f.message) for f in report.findings]


def test_p2_node_is_info_and_names_the_file(config):
    (sev, msg), = run(config, "<replace sel=\"//material[@name='b']/@shader\">x</replace>")
    assert sev == "info" and ONE in msg


def test_a_node_in_neither_file_is_still_an_error(config):
    (sev, msg), = run(config, "<replace sel=\"//material[@name='typo']/@shader\">x</replace>")
    assert sev == "error" and "sel matched nothing" in msg


def test_mixed_diff_pairs_each_op_with_its_own_verdict(config):
    got = run(config,
              "<!-- c --><replace sel=\"//material[@name='a']/@shader\">x</replace>"
              "<remove sel=\"//material[@name='typo']\"/>"
              "<remove sel=\"//material[@name='b']\"/>")
    assert [s for s, _ in got] == ["error", "info"]
    assert "typo" in got[0][1] and "'b'" in got[1][1]


def test_several_matches_in_the_sibling_stay_an_error(config):
    (sev, msg), = run(config, "<remove sel=\"//material[@name='twin']\"/>")
    assert sev == "error" and "matched 2 nodes" in msg


def test_guard_that_is_true_only_in_the_sibling(config):
    (sev, msg), = run(config, "<remove sel=\"//material[@name='b']\" if=\"//material[@name='b']\"/>")
    assert sev == "info" and ONE in msg
    (sev, msg), = run(config, "<remove sel=\"//material[@name='b']\" if=\"//nope\"/>")
    assert sev == "info" and "if= is false" in msg


def test_the_unmeasured_direction_and_other_files_stay_errors(config):
    (sev, _), = run(config, "<remove sel=\"//material[@name='a']\"/>", vpath=ONE)
    assert sev == "error"
    diff = etree.fromstring("<diff><remove sel=\"//material[@name='b']\"/></diff>")
    assert _siblings.applied_in_sibling(diff, "libraries/wares.xml", config) == {}
