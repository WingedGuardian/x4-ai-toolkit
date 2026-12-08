"""A failed startup save load must say WHICH menu exchange failed and WHY, not only "uncertain".

MEASURED 2026-12-03: a real run stalled behind a first-start privacy-policy dialog and x4run reported only
"UI exchange uncertain; never automatically resend", which named neither the exchange nor the underlying error.
"""
import importlib.util
from pathlib import Path

import pytest

from x4validate._livestartmenu import SessionUnavailable
from x4validate._x4run import _cause_chain

_host = importlib.util.spec_from_file_location("start_host_fixture", Path(__file__).with_name("test_livestartmenu_host.py"))
host = importlib.util.module_from_spec(_host)
_host.loader.exec_module(host)


def test_cause_chain_keeps_the_note_and_the_underlying_error():
    try:
        try:
            raise TimeoutError("dedicated UI pipe sent no complete reply; outcome unknown")
        except TimeoutError as inner:
            inner.add_note("during UI action 'observe'")
            raise SessionUnavailable("UI exchange uncertain; never automatically resend") from inner
    except SessionUnavailable as exc:
        text = _cause_chain(exc)
    assert text.startswith("UI exchange uncertain; never automatically resend <- TimeoutError: ")
    assert "dedicated UI pipe sent no complete reply" in text
    assert "[during UI action 'observe']" in text


def test_cause_chain_of_a_plain_error_is_its_message():
    assert _cause_chain(ValueError("nothing chained")) == "nothing chained"


def test_cause_chain_stops_on_a_cycle():
    a, b = RuntimeError("a"), RuntimeError("b")
    a.__cause__, b.__cause__ = b, a
    assert _cause_chain(a) == "a <- RuntimeError: b"


def test_a_lost_reply_names_the_ui_action_that_failed(tmp_path):
    client, pipe, _authority, _state = host.make_case(tmp_path)
    client.bind()
    pipe.lose = "observe"
    with pytest.raises(SessionUnavailable) as caught:
        client.observe()
    text = _cause_chain(caught.value)
    assert "during UI action 'observe'" in text, text
    assert "lost after native handling" in text, text
