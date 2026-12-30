"""PreToolUse guard: refuse launching helpers DETACHED (Windows DETACHED_PROCESS).

Scope: only the pattern that causes pop-up SPAM. Deliberately visible terminal work (a new console window,
CREATE_NEW_CONSOLE, Start-Process, a terminal the user opens) is NOT refused.

Why. MEASURED on Windows: a helper started with creationflags NO_WINDOW | NEW_PROCESS_GROUP | DETACHED_PROCESS has no
console, so every console program it starts without CREATE_NO_WINDOW gets a NEW VISIBLE window; a helper that read
processes through powershell.exe once a second produced a console pop-up every second for a whole run.
CREATE_NO_WINDOW alone gives the child a hidden console its own children inherit, and the child still outlives the
caller (measured), so detaching is never needed for that.

Registration. THIS hook is Claude Code only (agent/targets/claude/settings.json, through no-detached-launch.sh).
Codex and OpenCode (4.3.1) do not run it: the shared x4guard funnel treats a crashed guard as a DENY, which conflicts
with this hook's fail-open design, so their adapters (agent/guards/adapters/codex.py, opencode.py) consult the CORE
detector (tools/modding_harness/detached.py) in-process, after the funnel's verdict, and fail open with a visible
"NOT judged" note. The two detectors can disagree on a few commands. Known: the core reads a variable command word
as an interpreter, so `"$RG" -e 'creationflags=8' src` is refused by Codex and OpenCode and allowed here; the core
also reads an interpreter after env / timeout / nohup / an assignment, which this hook does not (limits below).
Which one Claude Code should use is decided from measurements in 4.4; this file is unchanged until then.
This hook does NOT read X4_GUARD: with X4_GUARD=off it still refuses (Codex and OpenCode turn their refusal into an
advisory and log it to GUARDS-OFF.log, like the other guards). Their exemption list (this file, its tests and
verifier) matches paths case-sensitively.

What is checked:
- Write / Edit / MultiEdit / NotebookEdit on CODE files. An Edit is judged on the file AFTER the edit (edits applied
  in order), statement by statement around each changed span, so a small edit that appends `| 0x8` to an existing
  creationflags line is seen.
- Bash / PowerShell / Monitor: text that runs or is written as code: -c/-e/-p/-Command and /c bodies after an
  interpreter or shell, which may be a bare name, a quoted path or a variable ("$PY", & $py) (nested up to 3 levels);
  heredoc, here-string and <<< bodies fed to an interpreter or written to a code file; quoted arguments of a command
  segment that writes a code file or pipes into an interpreter's stdin; the unquoted command itself (names only, no
  creationflags numbers: `rg creationflags=8 .` is a search). Code fed to Python is judged with Python's tokenizer.
  Commit messages and search patterns are quoted arguments of other commands and are not judged.
- A name counts only when USED as a launch flag: OR-combined (`A | X`), assigned (`flags = X`, `flags |= X`), or in a
  launch call (creationflags / Popen / CreateProcess / spawn); not its definition (`X = 0x8`), a mask test
  (`flags & X`, `& ~X`) or a data tuple. A creationflags number inside a subscript or call argument is not a flag.
Refused, per logical statement (bracketed and `|`-continued lines joined, at most 50 lines; comments, docstrings and
string contents blanked to the same length):
- DETACHED_PROCESS used as a flag (creationflags / Popen / CreateProcess / spawn / `|` / `|=` / assignment) and not
  negated with `~`;
- a creationflags value holding an integer literal with bit 0x8;
- Node `detached: true` / `.detached = true` (libuv sets DETACHED_PROCESS on Windows).
Unreadable input fails OPEN; the refusal is a JSON deny in Claude Code's PreToolUse shape.

Known limits (documented, not fixed):
- NOT caught: a flag constant renamed through data flow, or passed through a helper's keyword argument
  (`creationflags=f(x, flags=0x8)`); code generated inside Python string literals (string contents are blanked to avoid
  prose false positives).
- NOT caught: an inline script after a variable or quoted interpreter that is not the first word of the command: an
  environment assignment or wrapper before it (`PYTHONUTF8=1 "$PY" -c ...`, `timeout 60 "$PY" -c ...`, `nohup` or
  `env ... "$PY" -c ...`), leading arguments before the script flag (`"$PY" "${X4_PYI[@]}" -c ...`), and PowerShell
  `& "$env:PY" -c ...`, `& ${env:PY} -c ...` or bash `"${PY:-python}" -c ...` (the same prefixes before a bare `python`
  ARE caught).
- NOT refused: helpers started with `pythonw` or a `.pyw` (also console-less, so their console children pop windows the
  same way; some legitimate background helpers run that way).
- Known false positive (rare): Node `detached: true` is refused anywhere in JS/TS code, including a test that asserts
  the flag is absent and an option unrelated to processes.
- Known false positive (rare): an Edit to a shell script judges its whole 400-line window, so a script that already
  holds a bad launch can refuse an unrelated edit nearby. A refusal names the statement; rewrite it or build the token
  from parts.
"""
import io
import json
import os
import re
import shlex
import sys
import tokenize

NAMES = r"(?:DETACHED_PROCESS)"
NAMED = re.compile(r"(?<![\w.])(?:[A-Za-z_]\w*\.)*" + NAMES + r"\b")
LAUNCH_CONTEXT = re.compile(r"creation_?flags|Popen|CreateProcess|spawn", re.I)  # Go: CreationFlags:
FLAGS = re.compile(r"creation_?flags[\"'\]]*\s*(?:[=:(]|\|=)\s*", re.I)
QUOTED = re.compile(r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'")
QUOTED_ML = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'[^']*'")  # shell quoting: may span lines; '...' has no escapes
LITERAL = re.compile(r"(~\s*\(?\s*)?(?<![\w.])(0[xX][0-9a-fA-F]+|\d+)(?![\w.])")
NODE_DETACHED = re.compile(r"""(?:\bdetached["']?\s*:|\.detached\s*=)\s*true\b""")
CODE_FILES = (".py", ".pyw", ".pyi", ".ps1", ".psm1", ".psd1", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".cs",
              ".cpp", ".cc", ".cxx", ".c", ".h", ".hpp", ".ahk", ".bat", ".cmd", ".sh", ".bash", ".zsh", ".vbs",
              ".rs", ".go", ".java", ".ipynb")
INTERP_NAMES = r"(?:python[\d.]*w?|py|pythonw|node|deno|bun|pwsh|powershell|bash|sh|cmd)(?:\.exe)?"
# an interpreter word: bare (python) or a quoted path ("C:/Program Files/Python313/python.exe"); a variable ($PY,
# ${PY}, "$X4_PY", PowerShell & $py) counts only as the COMMAND word, never elsewhere (cat > "$NOTES" <<EOF is prose)
INTERP_BASE = (r"(?:(?<![\w.$-])" + INTERP_NAMES + r"(?![\w-])"
               r"|[\"'](?:[^\"'\n]*[\\/])?" + INTERP_NAMES + r"[\"'])")
VAR = r"\"?\$\{?[A-Za-z_]\w*\}?\"?"
CMD_POS = r"(?:^|[\n|;(&]|\b(?:do|then|else|exec)\b)\s*"
INTERP_TOKEN = r"(?:" + INTERP_BASE + r"|" + CMD_POS + VAR + r")"
INTERP = re.compile(r"(?im)" + INTERP_TOKEN)  # heredoc headers, here-string tails ("$PY" - <<EOF counts)
PIPE_TO_INTERP = re.compile(r"(?i)\|\s*&?\s*(?:" + INTERP_BASE + r"|" + VAR + r")(?:\s+-{1,2}[\w.-]+)*(?:\s+-)?\s*$")
HERE3 = re.compile(r"(?im)" + INTERP_TOKEN + r"[^|;&\n]*?<<<\s*(\"(?:[^\"\\]|\\.)*\"|'[^']*')")
_CODE_END = "(?:" + "|".join(re.escape(e) for e in CODE_FILES) + ")"
# One shell word that ends in a code file's extension. Its parts may be quoted ("$DIR"/d.py, "C:/a b"/d.py), and a
# backslash keeps the space after it.
CODE_PATH = (r"(?:\"[^\"\n]*\"|'[^'\n]*'|\\.|[^\s\"'\\|;&<>])+(?:"
             + "|".join("(?<=" + re.escape(e) + q + ")" for e in CODE_FILES for q in ("", '"', "'")) + r")(?!\w)")
_WRITER = r"\b(?:Set-Content|Add-Content|Out-File|tee)\b"
# From a writer to its file, but not past the next writer: that one is looked at by itself, and a long line stays fast.
WRITES_CODE = re.compile(r"(?i)(?:>>?\|?\s*" + CODE_PATH + "|" + _WRITER + r"(?:(?!" + _WRITER + r")[^|;\n])*?(?<=\s)" + CODE_PATH + ")")
CODE_NAME = re.compile(r"(?i)[\"'][^\n]*" + _CODE_END + r"[\"']")  # a quoted word that ends like a code file's path
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
HERESTRING = re.compile(r"@(['\"])\r?\n(.*?)\r?\n\1@", re.S)
# interpreter, then only its own options (-B, -3, -NoProfile, /d /s), then the script flag and a quoted script
#   an option may take one value (-X utf8, -ExecutionPolicy Bypass); combined flags ending in c count (bash -lc)
INLINE = re.compile(r"(?im)" + INTERP_TOKEN +
                    r"(?:\s+(?:-{1,2}[\w.-]+(?:\s+(?![-/\"'])[^\s\"';|&]+)?|/[a-z]))*?\s+"
                    r"(?:-\w*c|-e|-p|--eval|--print|-Command|/c|/k)\s+(\"(?:[^\"\\]|\\.)*\"|'[^']*')")
WINDOW = 200          # lines judged on each side of an edit
MAX_FILE = 4_000_000  # bytes; a bigger file is judged on the new text only
MAX_JOIN = 50         # physical lines one statement may span


# ---- same-length blanking ------------------------------------------------------------------------------------------

def blank(s):
    return re.sub(r"[^\n]", " ", s)


MIDDLE_TOKENS = {getattr(tokenize, n) for n in ("FSTRING_MIDDLE", "TSTRING_MIDDLE") if hasattr(tokenize, n)}
KEY = re.compile(r"(?i)creation_?flags|detached")  # keys kept visible: kw["creationflags"], {"detached": true}


def blank_strings(text, rx=QUOTED):
    """String contents to spaces, quotes kept, same length (so offsets survive). A string that IS the key
    `creationflags` (kw["creationflags"] = 8) is kept, so the flag value is still found."""
    def one(m):
        s = m.group(0)
        return s if KEY.fullmatch(s[1:-1]) else s[0] + blank(s[1:-1]) + s[-1]
    return rx.sub(one, text)


SLASH_FILES = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".cs", ".cpp", ".cc", ".cxx", ".c", ".h", ".hpp",
               ".rs", ".go", ".java")
BATCH_FILES = (".bat", ".cmd")
SHELL_FILES = (".sh", ".bash", ".zsh", ".ps1", ".psm1", ".bat", ".cmd")


def comment_style(low_path):
    """'slash' (// and /* */), 'batch' (REM / ::), 'none' (.ahk/.vbs: not stripped), else 'hash' (#)."""
    if low_path.endswith(SLASH_FILES):
        return "slash"
    if low_path.endswith(BATCH_FILES):
        return "batch"
    if low_path.endswith((".ahk", ".vbs")):
        return "none"
    return "hash"


def strip_comments(text, style="hash"):
    """Same-length comment blanking, quote-aware, per language: hash = `#` to line end (after a word boundary);
    slash = `//` to line end and `/* */` blocks (template literals in backticks count as quotes); batch = REM/:: lines."""
    if style == "batch":
        return "\n".join(blank(l) if re.match(r"\s*(?i:rem\s|::)", l) else l for l in text.split("\n"))
    if style == "none":
        return text
    chars, n, i, q, block = list(text), len(text), 0, None, False
    quotes = "'\"`" if style == "slash" else "'\""
    while i < n:
        ch = text[i]
        if block:
            if text.startswith("*/", i):
                chars[i] = chars[i + 1] = " "
                block = False
                i += 2
                continue
            if ch != "\n":
                chars[i] = " "
        elif q:
            if ch == "\\":
                i += 2
                continue
            if ch == q or ch == "\n" and q != "`":
                q = None
        elif ch in quotes:
            q = ch
        elif style == "slash" and text.startswith("/*", i):
            block = True
            chars[i] = chars[i + 1] = " "
            i += 2
            continue
        elif (ch == "#" and style == "hash" or style == "slash" and text.startswith("//", i)) and \
                (i == 0 or text[i - 1] in " \t;(,\n"):
            j = text.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                chars[k] = " "
            i = j
            continue
        i += 1
    return "".join(chars)


def python_strings(text):
    """Same-length, by Python's own tokenizer: blank the contents of every string token (docstrings and multi-line
    prose included; prefix and quotes kept), except a string that is the key `creationflags`. Untokenizable text
    (a partial window, a syntax error) is returned unchanged."""
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return text
    starts = [0]
    for line in text.split("\n"):
        starts.append(starts[-1] + len(line) + 1)
    chars = list(text)
    for t in toks:
        if t.type in MIDDLE_TOKENS:  # 3.12+: f-string (3.14: t-string) literal parts are their own tokens
            if KEY.fullmatch(t.string):
                continue
            a = starts[t.start[0] - 1] + t.start[1]
            b = starts[t.end[0] - 1] + t.end[1]
        elif t.type == tokenize.STRING:
            s = t.string
            q = min(i for i in (s.find('"'), s.find("'")) if i >= 0)
            ql = 3 if s[q:q + 3] in ('"""', "'''") else 1
            if KEY.fullmatch(s[q + ql:len(s) - ql]):
                continue
            a = starts[t.start[0] - 1] + t.start[1] + q + ql
            b = starts[t.end[0] - 1] + t.end[1] - ql
        else:
            continue
        for k in range(a, min(b, len(chars))):
            if chars[k] != "\n":
                chars[k] = " "
    return "".join(chars)


def statements(code):
    """Logical statements of blanked CODE: [(start, end, text)], text being the original slice (same offsets)."""
    lines = code.split("\n")
    out, start, depth, pos, n = [], 0, 0, 0, 0
    for idx, line in enumerate(lines):
        if n == 0:
            start = pos
        n += 1
        bare = blank_strings(line)
        depth = max(depth + sum(bare.count(c) for c in "([{") - sum(bare.count(c) for c in ")]}"), 0)
        pos += len(line) + 1
        nxt = lines[idx + 1].lstrip() if idx + 1 < len(lines) else ""
        joins = depth > 0 or bare.rstrip().endswith(("|", "\\")) or nxt.startswith("|") and not nxt.startswith("||")
        if joins and idx + 1 < len(lines) and n < MAX_JOIN:
            continue
        out.append((start, pos, code[start:pos]))
        n, depth = 0, 0
    return out


# ---- the rule -----------------------------------------------------------------------------------------------------

def flag_values(bare):
    """Each creationflags value in string-blanked BARE: up to the next top-level `,` `;`, closing bracket, or a line
    end outside brackets that is not continued with `|`."""
    out = []
    for m in FLAGS.finditer(bare):
        depth, i = 0, m.end()
        while i < len(bare):
            ch = bare[i]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif ch in ",;" and depth == 0:
                break
            elif ch == "\n" and depth == 0 and not (bare[m.end():i].rstrip().endswith(("|", "\\")) or
                                                     bare[i + 1:].lstrip().startswith("|")):
                break  # a value continues past a line end only inside brackets or around `|`
            i += 1
        out.append(bare[m.end():i])
    return out


def outer_only(expr):
    """EXPR with subscripts and keyword-argument values blanked: in creationflags=table[8] or pick(level=8) the 8 is an
    index or an option, not a flag. Positional call arguments stay judged (getattr(subprocess, "DETACHED_PROCESS",
    0x8) is the usual portable spelling), and so do grouping parentheses, including after a keyword (else (A | 0x8))."""
    out, frames = list(expr), []  # frame: [kind, in_keyword_value]; kind "index" | "call" (any parenthesis: a
    for i, ch in enumerate(expr):  # grouping one holds no name=value, so treating it as a call changes nothing)
        if ch in "([{":
            frames.append(["index" if ch == "[" else "call", False])
            continue
        if ch in ")]}":
            if frames:
                frames.pop()
            continue
        if frames and frames[-1][0] == "call":
            if ch == ",":
                frames[-1][1] = False
            elif ch == "=" and re.search(r"(?<![=!<>])[A-Za-z_]\w*\s*$", expr[:i]) and expr[i + 1:i + 2] != "=":
                frames[-1][1] = True
                continue
        if any(f[0] == "index" or f[0] == "call" and f[1] for f in frames):
            out[i] = " "
    return "".join(out)


def named_use(bare, m):
    """Is this occurrence of the flag's name USED as a launch flag?"""
    before, after = bare[:m.start()], bare[m.end():]
    if re.search(r"[~&]\s*\(?\s*$", before):
        return False  # flags & ~DETACHED_PROCESS removes it; flags & DETACHED_PROCESS tests it
    if re.match(r"\s*=(?!=)", after):
        return False  # the constant's own definition: DETACHED_PROCESS = 0x00000008
    return bool(re.search(r"(?<!\\)\|\s*\(?\s*$|(?<![=!<>])=\s*$", before) or  # A | X ; flags = X ; flags |= X
                re.match(r"\s*\)?\s*\|(?![|=])", after) or
                LAUNCH_CONTEXT.search(bare))


def bad_statement(code, literals=True):
    """True when one logical statement (comments/docstrings already blanked) launches detached. LITERALS False skips
    the creationflags number check (plain shell text: `rg creationflags=8 .` is a search, not code)."""
    bare = blank_strings(code)
    for m in NAMED.finditer(bare):
        if named_use(bare, m):
            return True
    for expr in (flag_values(bare) if literals else []):
        for neg, lit in LITERAL.findall(outer_only(expr)):
            if neg:
                continue
            try:
                value = int(lit, 10) if re.fullmatch(r"0\d+", lit) else int(lit, 0)
            except ValueError:
                continue
            if value >= 0x100000000:
                continue
            if value & 0x8:
                return True
    return bool(NODE_DETACHED.search(bare))


def first_bad(text, spans=None, style="hash", python=False, literals=True):
    """The first offending statement, or None. SPANS [(start, end)] limit to statements overlapping any span; the
    whole text is tokenized and comment-stripped FIRST, then cut to a window around the spans (same offsets)."""
    code = python_strings(text) if python else text
    code = strip_comments(code, style)
    if spans:
        code = window(code, spans)
    for s, e, stmt in statements(code):
        if spans and not any(s < b + 1 and e > a for a, b in spans):
            continue
        if bad_statement(stmt, literals):
            return " ".join(stmt.split())
    return None


def shell_payloads(command, depth=0):
    """Parts of a shell command that run as code or are written into a code file (see module docstring)."""
    out, rest, pos = [], [], 0
    for m in HEREDOC.finditer(command):
        if m.start() < pos:
            continue
        nl = command.find("\n", m.end())
        if nl < 0:
            break
        header = command[command.rfind("\n", 0, m.start()) + 1:nl]
        end = re.compile(r"(?m)^[ \t]*" + re.escape(m.group(2)) + r"[ \t]*$").search(command, nl + 1)
        body_end = end.start() if end else len(command)
        if INTERP.search(header) or WRITES_CODE.search(header):
            out.append(as_python(header, command[nl + 1:body_end]))
        rest.append(command[pos:nl + 1])
        pos = end.end() if end else len(command)
    rest.append(command[pos:])
    plain = "".join(rest)
    for m in HERESTRING.finditer(plain):  # PowerShell @' ... '@ | python - / | Set-Content x.py
        tail = plain[m.end():m.end() + 200].split("\n")[0]
        if INTERP.search(tail) or WRITES_CODE.search(tail):
            out.append(as_python(tail, m.group(2)))
    plain = HERESTRING.sub(lambda m: blank(m.group(0)), plain)
    for m in list(INLINE.finditer(plain)) + list(HERE3.finditer(plain)):  # python -c "..." / python <<< "..."
        body = m.group(1)[1:-1]
        body = body.replace('\\"', '"') if m.group(1)[0] == '"' else body
        out.append(as_python(plain[m.start():m.start(1)], body))
        if depth < 3:
            out.extend(shell_payloads(body, depth + 1))
    for seg in segments(plain):  # echo "..." > x.py / "..." | Set-Content x.py / echo "..." | python -
        # Only the paths are kept, and without the characters that would read as a redirect of their own.
        writes = WRITES_CODE.search(QUOTED_ML.sub(
            lambda m: re.sub("[|;&<>]", "_", m.group(0)) if CODE_NAME.fullmatch(m.group(0)) else "''", seg))
        piped = PIPE_TO_INTERP.search(seg.rstrip(" \t;&"))
        if writes or piped:
            kind = (writes.group(0) if writes else "") + (piped.group(0) if piped else "")
            out.extend(as_python(kind, m.group(0)[1:-1].replace("\\n", "\n")) for m in QUOTED_ML.finditer(seg))
    out.append(PLAIN + QUOTED_ML.sub("''", plain))
    return out


PLAIN = "\0plain\0"  # marks the plain command text: judged without the creationflags number check
PY = "\0py\0"        # marks code fed to a Python interpreter or written to a .py file: judged with Python's tokenizer
IS_PYTHON = re.compile(r"(?i)python[\d.]*w?(?:\.exe)?|(?<![\w.-])py(?:\.exe)?(?![\w-])|\.pyw?\b")


def as_python(context, body):
    """BODY marked for Python judging when CONTEXT (the interpreter or target) is Python."""
    return PY + body if IS_PYTHON.search(context) else body


def segments(command):
    """COMMAND split on `;` `&&` `||` and line ends outside quotes (pipes stay together: `"..." | Set-Content x.py`)."""
    bare = QUOTED_ML.sub(lambda m: "x" * len(m.group(0)), command)  # a line break INSIDE quotes is not a cut
    cuts = [0] + [m.end() for m in re.finditer(r";|&&|\|\||\n", bare)] + [len(command)]
    return [command[a:b] for a, b in zip(cuts, cuts[1:])]


def after_edits(path, edits):
    """(text_after, spans) applying EDITS in order to the file, LF-normalised; None when not applicable."""
    try:
        if os.path.getsize(path) > MAX_FILE:
            return None
        with open(path, encoding="utf-8", errors="replace", newline="") as f:
            text = f.read().replace("\r\n", "\n")
    except OSError:
        return None
    spans = []
    for e in edits:
        old = str(e.get("old_string") or "").replace("\r\n", "\n")
        new = str(e.get("new_string") or "").replace("\r\n", "\n")
        if not old or old not in text:
            return None
        hits, i = [], text.find(old)
        while i >= 0:
            hits.append(i)
            if not e.get("replace_all"):
                break
            i = text.find(old, i + len(old))
        shift, delta = 0, len(new) - len(old)
        spans = [(a + delta * sum(h < a for h in hits), b + delta * sum(h < a for h in hits)) for a, b in spans]
        for h in hits:
            spans.append((h + shift, h + shift + len(new)))
            shift += delta
        text = text.replace(old, new) if e.get("replace_all") else text[:hits[0]] + new + text[hits[0] + len(old):]
    return text, spans


def window(text, spans):
    """Cut TEXT to WINDOW lines around SPANS (same offsets: outside lines are blanked)."""
    lo = max(0, min(a for a, _ in spans))
    hi = max(b for _, b in spans)
    a = text.rfind("\n", 0, lo)
    for _ in range(WINDOW):
        a = text.rfind("\n", 0, a) if a > 0 else -1
    b = hi
    for _ in range(WINDOW):
        b = text.find("\n", b + 1)
        if b < 0:
            b = len(text)
            break
    a = max(a, 0)
    return blank(text[:a]) + text[a:b] + blank(text[b:])


def judge_shell(command):
    for payload in shell_payloads(command):
        plain, python = payload.startswith(PLAIN), payload.startswith(PY)
        text = payload[len(PLAIN):] if plain else payload[len(PY):] if python else payload
        hit = first_bad(text, python=python, literals=not plain)
        if hit:
            return hit
    return None


def judge(tool, inp):
    """The offending statement for this call, or None."""
    path = str(inp.get("file_path") or inp.get("notebook_path") or "").replace("\\", "/")
    if tool in ("Bash", "PowerShell", "Monitor"):
        command = inp.get("command")
        if isinstance(command, list):
            command = shlex.join(map(str, command))  # keeps the script argument quoted, so -c "..." is seen
        return judge_shell(command) if isinstance(command, str) else None
    if tool not in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        return None
    low = path.lower()
    if not low.endswith(CODE_FILES):
        return None  # notes and docs may describe the flag
    style, python = comment_style(low), low.endswith((".py", ".pyw", ".pyi"))
    shell_file = low.endswith(SHELL_FILES)
    if tool == "Write":
        content = str(inp.get("content") or "")
        if len(content) > MAX_FILE:
            content = content[:MAX_FILE]
        if shell_file:  # a script file holds the same -c / -e / heredoc shapes as a command line
            return judge_shell(strip_comments(content, style)) or first_bad(content, style=style)
        if low.endswith(".ipynb"):
            try:
                content = "\n".join("".join(c.get("source") or []) for c in json.loads(content).get("cells", []))
                python = True
            except (ValueError, AttributeError, TypeError):
                pass
        return first_bad(content, style=style, python=python)
    if tool == "NotebookEdit":
        return first_bad(str(inp.get("new_source") or ""), python=True)
    edits = [inp] if tool == "Edit" else [e for e in (inp.get("edits") or []) if isinstance(e, dict)]
    done = after_edits(path, edits)
    if done and done[1]:
        if shell_file:
            hit = judge_shell(window(strip_comments(done[0], style), done[1]))
            if hit:
                return hit
        return first_bad(done[0], spans=done[1], style=style, python=python)
    for e in edits:  # file unreadable / old text absent: judge the new text alone
        hit = first_bad(str(e.get("new_string") or ""), style=style, python=python)
        if hit:
            return hit
    return None


def main():
    try:
        raw = sys.stdin.buffer.read()
        payload = json.loads(raw.decode("utf-8-sig", "replace"))
        hit = judge(payload.get("tool_name"), payload.get("tool_input") or {})
    except Exception as error:  # fail open: a parser bug must not block every edit
        print("no-detached-launch: could not read the call ({}); allowed".format(type(error).__name__), file=sys.stderr)
        return 0
    if not hit:
        return 0
    reason = ("no-detached-launch: this launches a process DETACHED ({!r}). A detached process "
              "has no console, so every console program it starts gets a visible window on the user's desktop "
              "(measured: a pop-up every second for a whole headless run). "
              "Use creationflags=CREATE_NO_WINDOW (0x08000000), optionally | CREATE_NEW_PROCESS_GROUP "
              "(0x200): the child gets a hidden console and still outlives the caller.").format(hit[:140])
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
