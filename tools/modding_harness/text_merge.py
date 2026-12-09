"""Undo a test's own line edits in a file that someone else also edited during the run.

Three versions of one text file meet at cleanup: the ORIGINAL the test found, the
PUBLISHED bytes the test wrote, and the CURRENT bytes on disk. Lines the test
changed (original -> published) go back to the original; lines changed by anyone
else since publication (published -> current) stay as they are now.

The comparison is by line, so it works the same for YAML, INI, XML, JSON or any
other text without a parser. It refuses (returns None) rather than guess when:
- both sides changed the same line;
- either side inserted lines exactly at the edge of the other's change, where
  the order of the two is ambiguous (user ruling 2026-12-08: edits on
  neighbouring lines are merged; only shared lines and ambiguous insertions refuse);
- a version is not UTF-8 text or holds a NUL byte (binary content).
The caller then keeps the live file and reports it.

Known limit (diff3 ambiguity): when a file holds several identical lines, the line
matcher can pair a deleted or changed copy with the wrong one, so an undo may land on
a neighbouring duplicate. The merged file then holds the same lines in a slightly
different place; nothing is lost, since the original and every version stay in the
journal.
"""
from __future__ import annotations

from difflib import SequenceMatcher


def _lines(data):
    if b"\x00" in data:
        return None
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return data.splitlines(keepends=True)


def _hunks(base, other):
    """Changed regions as (start, end, replacement lines) over base's line numbers."""
    matcher = SequenceMatcher(None, base, other, autojunk=False)
    return [(i1, i2, other[j1:j2]) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal"]


def is_text(data: bytes) -> bool:
    """True for UTF-8 text without NUL bytes, the only content this module merges."""
    return _lines(data) is not None


def _clash(start, end, other_start, other_end):
    """Half-open line ranges over the published file. Shared lines clash; so does an
    insertion (an empty range) sitting inside or at either edge of the other change."""
    if start < other_end and other_start < end:
        return True
    if start == end and other_start <= start <= other_end:
        return True
    return other_start == other_end and start <= other_start <= end


def undo_test_edits(original: bytes, published: bytes, current: bytes):
    """Return CURRENT with the test's edits reverted, or None when that is not clean."""
    texts = [_lines(data) for data in (original, published, current)]
    if any(text is None for text in texts):
        return None
    original_lines, published_lines, current_lines = texts
    undo = _hunks(published_lines, original_lines)
    others = _hunks(published_lines, current_lines)
    for start, end, _ in undo:
        for other_start, other_end, _ in others:
            if _clash(start, end, other_start, other_end):
                return None
    merged, position = [], 0
    for start, end, replacement in sorted(undo + others, key=lambda hunk: (hunk[0], hunk[1])):
        merged.extend(published_lines[position:start])
        merged.extend(replacement)
        position = end
    merged.extend(published_lines[position:])
    return b"".join(merged)
