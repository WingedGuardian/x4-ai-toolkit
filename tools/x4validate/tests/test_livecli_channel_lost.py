"""`groundtruth` and `harvest` when the channel fails part way through.

What the engine already answered must reach the file, and the run must exit 3: the cells
that were never answered are a non-answer, not a clean harvest.
"""
from __future__ import annotations

import pytest

from test_audit0924_runtime import _FakeLive, _stub_live
from x4validate import _livecli, _livepipe
from x4validate._livepipe import LiveQueryDegraded, LiveQueryUnavailable


def _answers(verb, args, seq):
    replies = {"probe": "build=1", "galaxyprobe": "sectors.total=1",
               "globals": "pages=1 matched=1\tname", "objects": "shown=0 matched=0",
               "player": "occupiedship=5ULL\tsectorid=ID: 1", "stations": "shown=1\t6ULL|station",
               "component": f"{args[-1] if args else ''}=7", "macro": "7"}
    return _livepipe.Reply(seq, "OK", replies[verb])


def _run(monkeypatch, tmp_path, command, answer):
    fake = _FakeLive(answer)
    _stub_live(monkeypatch, fake)
    dest = tmp_path / "out.tsv"
    return _livecli.main([command, "--out", str(dest)]), dest, fake


@pytest.mark.parametrize("command", ["groundtruth", "harvest"])
def test_a_complete_run_exits_0(monkeypatch, tmp_path, command):
    rc, dest, _ = _run(monkeypatch, tmp_path, command, _answers)
    assert rc == 0
    assert "errored=0" in dest.read_text(encoding="utf-8")


@pytest.mark.parametrize("command", ["groundtruth", "harvest"])
def test_a_channel_lost_part_way_keeps_the_answers_and_exits_3(
        monkeypatch, tmp_path, capsys, command):
    def answer(verb, args, seq):
        if seq >= 10:
            raise LiveQueryUnavailable("simulated: the pipe is gone")
        return _answers(verb, args, seq)

    rc, dest, fake = _run(monkeypatch, tmp_path, command, answer)
    text = dest.read_text(encoding="utf-8")
    assert rc == 3
    assert "present=9 " in text, text[:400]
    assert "simulated: the pipe is gone" in text
    assert "simulated: the pipe is gone" in capsys.readouterr().err
    assert len(fake.calls) == 10, "nothing more may be sent once the channel is lost"


@pytest.mark.parametrize("command", ["groundtruth", "harvest"])
def test_a_channel_that_never_answered_writes_no_file(monkeypatch, tmp_path, command):
    def answer(verb, args, seq):
        raise LiveQueryUnavailable("simulated: silent from the start")

    rc, dest, _ = _run(monkeypatch, tmp_path, command, answer)
    assert rc == 2
    assert not dest.exists()


@pytest.mark.parametrize("command", ["groundtruth", "harvest"])
def test_mostly_degraded_replies_exit_3(monkeypatch, tmp_path, capsys, command):
    def answer(verb, args, seq):
        if seq > 2:
            raise LiveQueryDegraded("simulated: reply out of sequence")
        return _answers(verb, args, seq)

    rc, dest, _ = _run(monkeypatch, tmp_path, command, answer)
    assert rc == 3
    assert dest.exists()
    assert "NON-ANSWER" in capsys.readouterr().out
