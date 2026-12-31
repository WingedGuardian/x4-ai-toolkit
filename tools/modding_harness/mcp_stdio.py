"""A minimal Model Context Protocol server over stdio, standard library only.

MCP's stdio transport is JSON-RPC 2.0 with one message per line on stdin/stdout (UTF-8, no embedded newlines).
A server only needs four methods to offer tools: `initialize`, `tools/list`, `tools/call` and `ping`; notifications
(no `id`, or a null one) are never answered. Anything else that carries an `id` gets "method not found", a line that
is not JSON gets a parse error, and a batch (protocol 2025-03-26) gets one array of replies, so a host never waits on
a request this server ignored.

stdout carries protocol messages ONLY: any other byte there corrupts the host's reader. Nothing here prints, replies
are ASCII-escaped JSON (a lone surrogate in a tool's text cannot break the encoding), and a tool's unexpected
exception becomes a tool error result (`isError`), never a crash, so one bad call does not end the session's server.
When the host closes stdout the server returns quietly.
"""
from __future__ import annotations

import json
import sys

VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")     # newest first; the client's choice is echoed if known
MAX_LINE = 1024 * 1024                                       # bytes of one request read at all


class _Closed(Exception):
    """The host closed our stdout: nothing more can be said."""


def _send(stdout, message) -> None:
    data = json.dumps(message, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n"
    try:
        stdout.write(data)
        stdout.flush()
    except (OSError, ValueError) as exc:                    # BrokenPipe, or writing to a closed file
        raise _Closed() from exc


def _error(rid, code, message):
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def _handle(msg, server_info, tools, names, call, on_initialize, refused, pass_meta=False):
    """One request -> its reply, or None for a notification."""
    if not isinstance(msg, dict):
        return _error(None, -32600, "invalid request")
    method, rid, params = msg.get("method"), msg.get("id"), msg.get("params")
    if rid is None:                                          # a notification (or a null id): never answered
        return None
    if method == "initialize":
        params = params if isinstance(params, dict) else {}
        asked = params.get("protocolVersion")
        result = {"protocolVersion": asked if asked in VERSIONS else VERSIONS[0],
                  "capabilities": {"tools": {"listChanged": False}}, "serverInfo": dict(server_info)}
        if on_initialize is not None:
            try:
                text = on_initialize(params)
            except Exception as exc:                         # noqa: BLE001 -- the session still gets its tools
                text = "This server could not finish starting: {}".format(type(exc).__name__)
            if text:
                result["instructions"] = text
        return {"jsonrpc": "2.0", "id": rid, "result": result}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": list(tools)}}
    if method == "tools/call":
        params = params if isinstance(params, dict) else {}
        name, args = params.get("name"), params.get("arguments", {})
        if args is None:
            args = {}
        if not isinstance(name, str) or name not in names or not isinstance(args, dict):
            return _error(rid, -32602, "unknown tool or arguments that are not an object")
        meta = params.get("_meta")
        try:
            text = str(call(name, args, meta if isinstance(meta, dict) else {}) if pass_meta else call(name, args))
            failed = False
        except refused as exc:                               # noqa: B030 -- a tuple of exception types
            text, failed = str(exc), True
        except Exception as exc:                             # noqa: BLE001 -- one bad call must not end the server
            text, failed = "internal error ({})".format(type(exc).__name__), True
        return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": text}],
                                                        "isError": failed}}
    return _error(rid, -32601, "method not found: {}".format(str(method)[:100]))


def run(server_info, tools, call, on_initialize=None, refused=(), stdin=None, stdout=None, pass_meta=False) -> int:
    """Serve until stdin closes. `call(name, arguments)` returns the result text or raises; an exception of a type in
    `refused` is shown to the model as written, any other as "internal error". `on_initialize(params)` may return
    instructions for the host to give the model. With `pass_meta`, `call(name, arguments, meta)` also gets the
    request's `_meta` object ({} when absent or not an object): Codex names the conversation there."""
    stdin = stdin if stdin is not None else sys.stdin.buffer
    stdout = stdout if stdout is not None else sys.stdout.buffer
    names = {t["name"] for t in tools}
    try:
        while True:
            line = stdin.readline(MAX_LINE + 1)
            if not line:
                return 0
            if len(line) > MAX_LINE:
                while line and not line.endswith(b"\n"):          # drain the rest of an oversized line
                    line = stdin.readline(MAX_LINE)
                _send(stdout, _error(None, -32600, "request too large"))
                continue
            if not line.strip():
                continue
            try:
                msg = json.loads(line.decode("utf-8-sig"))
            except (ValueError, UnicodeDecodeError, RecursionError):
                _send(stdout, _error(None, -32700, "parse error"))
                continue
            if isinstance(msg, list):
                replies = [r for r in (_handle(m, server_info, tools, names, call, on_initialize, refused, pass_meta)
                                       for m in msg) if r is not None] if msg else [_error(None, -32600, "empty batch")]
                if replies:
                    _send(stdout, replies)
                continue
            reply = _handle(msg, server_info, tools, names, call, on_initialize, refused, pass_meta)
            if reply is not None:
                _send(stdout, reply)
    except _Closed:
        return 0
