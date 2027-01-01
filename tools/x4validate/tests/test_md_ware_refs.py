"""`ware.<id>` lookups inside MD/aiscript EXPRESSIONS.

`find_dangling` reads only @ware attributes and skips every expression-shaped value, so
`<add_blueprints wares="[ware.a, ware.b]"/>` was never checked: a misspelt id printed
`0 error(s)`.

The keyword is clean (vanilla scriptproperties.xml:2927: `<keyword name="ware">` imports
`/wares/ware/@id` only), so every `ware.<name>` is an id or the dynamic `ware.{expr}`.
"""

from lxml import etree

from x4validate import _check, _merge, _refs


def _game(tmp_path):
    ref = tmp_path / "reference"
    (ref / "libraries").mkdir(parents=True)
    (ref / "libraries" / "wares.xml").write_bytes(
        b'<wares><ware id="ore"/><ware id="energycells"/></wares>')
    (ref / "index").mkdir()
    (ref / "index" / "macros.xml").write_bytes(b"<index/>")
    (ref / "index" / "components.xml").write_bytes(b"<index/>")
    return ref


def _md(mod, name, body):
    (mod / "md").mkdir(parents=True, exist_ok=True)
    (mod / "md" / name).write_bytes(body)


def _lookups(xml: bytes):
    return _refs.md_ware_lookups(etree.fromstring(xml))


# --- the scanner ---------------------------------------------------------------

def test_scanner_reads_every_id_of_an_add_blueprints_list():
    got = _lookups(b'<a><add_blueprints wares="[ware.ore, ware.energycells,\n ware.x_1]"/></a>')
    assert [g.ware for g in got] == ["ore", "energycells", "x_1"]


def test_scanner_ignores_properties_variables_and_other_keywords():
    """`.ware` is a PROPERTY, `$ware` a variable, `warebasket.` another keyword."""
    got = _lookups(b'<a x="$offer.ware.name" y="event.param.ware" z="$ware.id" '
                   b'w="warebasket.food" v="this.ship.ware.id"/>')
    assert got == [], [g.ware for g in got]


def test_scanner_takes_the_id_not_the_property_after_it():
    got = _lookups(b'<a exact="ware.energycells.averageprice"/>')
    assert [g.ware for g in got] == ["energycells"]


def test_scanner_marks_tolerant_and_dynamic_forms_instead_of_dropping_them():
    got = _lookups(b'<a x="@ware.maybe" y="ware.{$id}"/>')
    assert [(g.ware, g.tolerant, g.dynamic) for g in got] == [("maybe", True, False),
                                                               ("{", False, True)]


def test_scanner_reads_no_ware_out_of_text_or_a_comment_attribute():
    """Vanilla names wares in both; a removed one there is no error."""
    got = _lookups(b"""<a comment="was ware.old" text="'removed %s (ware.gone), it\\'s ware.gone2'.[ware.real]"/>""")
    assert [g.ware for g in got] == ["real"]


def test_scanner_marks_a_question_about_a_ware_as_tolerant():
    got = _lookups(b'<a x="ware.maybe?" y="if ware.sure then 1 else 2"/>')
    assert [(g.ware, g.tolerant) for g in got] == [("maybe", True), ("sure", False)]


def test_scanner_skips_comments_and_diff_selectors():
    got = _lookups(b'<diff><!-- ware.commented_out --><add sel="//x[@a=\'ware.sel\']" '
                   b'if="ware.cond"><b exact="ware.real"/></add></diff>')
    assert [g.ware for g in got] == ["real"]


def test_scanner_reads_an_attribute_set_through_diff_op_text():
    got = _lookups(b'<diff><replace sel="//set_value/@exact">ware.via_replace</replace>'
                   b'<add sel="//set_value" type="@exact">ware.via_add</add>'
                   b'<replace sel="//set_value">ware.not_an_attribute</replace></diff>')
    assert [g.ware for g in got] == ["via_replace", "via_add"]


def test_script_vpath_covers_direct_and_nested_scripts_only():
    assert _refs.is_script_vpath("md/x.xml")
    assert _refs.is_script_vpath("aiscripts/x.xml")
    assert _refs.is_script_vpath("extensions/other_mod/md/x.xml")
    assert not _refs.is_script_vpath("libraries/wares.xml")
    assert not _refs.is_script_vpath("extensions/other_mod/libraries/x.xml")


# --- the check -------------------------------------------------------------------

def test_tier_a_reports_a_missing_lookup_as_WARN_not_a_gate(tmp_path):
    """Tier A cannot see other mods, so it must not gate on a question it cannot answer."""
    ref = _game(tmp_path)
    mod = tmp_path / "mod"
    _md(mod, "bp.xml", b'<mdscript name="X"><cues><cue name="C"><actions>'
                       b'<add_blueprints wares="[ware.ore, ware.no_such_ware]"/>'
                       b'</actions></cue></cues></mdscript>')
    report = _check.Report()
    _check.check_references(mod, _merge.Config(reference=ref), report)
    hits = [f for f in report.findings if "no_such_ware" in f.message]
    assert len(hits) == 1 and hits[0].severity == "warn", hits
    assert "--tier b" in hits[0].message
    assert not [f for f in report.findings if "ware.ore" in f.message]
    assert not report.errors


def test_tier_b_gates_a_lookup_that_still_dangles(tmp_path):
    ref = _game(tmp_path)
    other = tmp_path / "other"
    (other / "libraries").mkdir(parents=True)
    (other / "libraries" / "wares.xml").write_bytes(b'<diff><add sel="/wares"><ware id="w2"/></add></diff>')
    mod = tmp_path / "mod"
    _md(mod, "bp.xml", b'<mdscript name="X"><cues><cue name="C"><actions>'
                       b'<add_blueprints wares="[ware.no_such_ware]"/></actions></cue></cues></mdscript>')
    report = _check.Report()
    _check.check_references(mod, _merge.Config(reference=ref, overlays=(other,)), report)
    hits = [f for f in report.findings if "no_such_ware" in f.message]
    assert len(hits) == 1 and hits[0].severity == "error", hits
    assert report.errors


def test_tier_b_resolves_a_ware_another_mod_defines(tmp_path):
    """A script of one mod names the wares of another."""
    ref = _game(tmp_path)
    other = tmp_path / "other"
    (other / "libraries").mkdir(parents=True)
    (other / "libraries" / "wares.xml").write_bytes(
        b'<diff><add sel="/wares"><ware id="defined_by_another_mod"/></add></diff>')
    mod = tmp_path / "mod"
    _md(mod, "bp.xml", b'<mdscript name="X"><cues><cue name="C"><actions>'
                       b'<add_blueprints wares="[ware.defined_by_another_mod]"/>'
                       b'</actions></cue></cues></mdscript>')
    report = _check.Report()
    _check.check_references(mod, _merge.Config(reference=ref, overlays=(other,)), report)
    assert not [f for f in report.findings if "defined_by_another_mod" in f.message]


def test_a_ware_the_mod_itself_defines_resolves(tmp_path):
    ref = _game(tmp_path)
    mod = tmp_path / "mod"
    (mod / "libraries").mkdir(parents=True)
    (mod / "libraries" / "wares.xml").write_bytes(
        b'<diff><add sel="/wares"><ware id="my_own_ware"/></add></diff>')
    _md(mod, "bp.xml", b'<mdscript name="X"><cues><cue name="C"><actions>'
                       b'<add_blueprints wares="[ware.my_own_ware]"/></actions></cue></cues></mdscript>')
    report = _check.Report()
    _check.check_references(mod, _merge.Config(reference=ref), report)
    assert not [f for f in report.findings if "my_own_ware" in f.message]


def test_the_note_announces_what_was_checked_and_what_was_not_judged(tmp_path):
    """A skip narrows the data, so it must announce itself."""
    ref = _game(tmp_path)
    mod = tmp_path / "mod"
    _md(mod, "a.xml", b'<mdscript name="X"><cues><cue name="C"><actions>'
                      b'<set_value name="$a" exact="ware.ore"/><set_value name="$b" exact="@ware.opt"/>'
                      b'<set_value name="$c" exact="ware.{$id}"/></actions></cue></cues></mdscript>')
    report = _check.Report()
    _check.check_references(mod, _merge.Config(reference=ref), report)
    note = next(n for n in report.notes if n.startswith("reference defs:"))
    assert "script ware lookups: 1 checked in 1 md/aiscript file(s)" in note, note
    assert "1 that allow a missing ware (@ware.x, ware.x?)" in note and "1 dynamic ware.{...}" in note, note
    assert not [f for f in report.findings if "opt" in f.message]


def test_aiscripts_are_checked_too(tmp_path):
    ref = _game(tmp_path)
    mod = tmp_path / "mod"
    (mod / "aiscripts").mkdir(parents=True)
    (mod / "aiscripts" / "s.xml").write_bytes(
        b'<aiscript name="s"><attention min="unknown"><actions>'
        b'<set_value name="$w" exact="ware.ai_missing"/></actions></attention></aiscript>')
    report = _check.Report()
    _check.check_references(mod, _merge.Config(reference=ref), report)
    assert [f for f in report.findings if "ai_missing" in f.message]


def test_the_check_can_actually_fail(tmp_path):
    """Proven-to-fail guard: the same file with the id defined must go quiet, so the
    finding above is caused by the missing definition and nothing else."""
    ref = _game(tmp_path)
    mod = tmp_path / "mod"
    body = (b'<mdscript name="X"><cues><cue name="C"><actions>'
            b'<add_blueprints wares="[ware.toggle_me]"/></actions></cue></cues></mdscript>')
    _md(mod, "bp.xml", body)
    report = _check.Report()
    _check.check_references(mod, _merge.Config(reference=ref), report)
    assert [f for f in report.findings if "toggle_me" in f.message]
    (ref / "libraries" / "wares.xml").write_bytes(b'<wares><ware id="toggle_me"/></wares>')
    report = _check.Report()
    _check.check_references(mod, _merge.Config(reference=ref), report)
    assert not [f for f in report.findings if "toggle_me" in f.message]


def test_a_lookup_in_a_guarded_off_op_is_info_and_in_an_open_one_is_not(tmp_path):
    """The key of `Report.guarded_off` is the op position: a comment must not shift it."""
    ref = _game(tmp_path)
    (ref / "md").mkdir()
    (ref / "md" / "v.xml").write_bytes(b'<mdscript name="V"><cues/></mdscript>')
    mod = tmp_path / "mod"
    add = (b'<add sel="/mdscript/cues"%s><cue name="C"><actions>'
           b'<set_value name="$a" exact="ware.%s"/></actions></cue></add>')
    _md(mod, "v.xml", b"<diff><!-- c -->" + add % (b"", b"open_op")
        + add % (b' if="//nope"', b"guarded_op") + b"</diff>")
    config = _merge.Config(reference=ref, overlays=(tmp_path / "none",))
    report = _check.Report()
    report.guarded_off.add(("md/v.xml", 1))
    _check.check_references(mod, config, report)
    got = {w: f.severity for f in report.findings for w in ("open_op", "guarded_op")
           if f"ware.{w}" in f.message}
    assert got == {"open_op": "error", "guarded_op": "info"}
