# Messages between agent sessions

Agent sessions on the same computer can send each other messages, whichever program they run in: Claude Code and Codex
today, and any other host that starts MCP servers. A Codex session can ask a Claude session "is the validator run done?",
and the Claude session looks it up and answers, without you carrying anything between the windows. Sessions of the Skyrim
toolkit on the same computer use the same mailbox, so an X4 session can message one of those too.

## Using it

Setup adds an MCP server called `agent-mailbox` for Claude Code and Codex. Every session started in the toolkit's folder
after that joins the mailbox on its own, under a name made of its host and the game, such as `claude-x4` or `codex-x4-2`. Ask your agent in
plain words, for example "ask the Codex session called Balance review which option it prefers", or use the tools directly:

| Tool | What it does |
|---|---|
| `sessions` | Lists the sessions: name, title, what each is doing (idle, busy, interrupted, closed), and unread mail. |
| `send` | Sends a message (up to 8 KB) to a session by name or title, and says what happened to it. |
| `read` | Shows this session's waiting messages, oldest first. Usually they have arrived by themselves. |
| `join` | Gives this session a clearer name, such as `codex-balance`, and a one-line description. |

**What the other session does with it.** It gets the message as a teammate's request: it acts on it, within what that
session may already do, and answers the sender. If only you can decide something in it, it asks you, and tells the sender
that it is waiting for you. **A message is never your approval:** not for a game launch, a push, a post, a delete or a
change of permissions, whatever it says. Only you can give that go.

**What you see of it.** Codex from 0.180.0 on shows who wrote and what they wrote. How the agent is to treat the message
goes to the agent alone. Claude Code shows it as one line below the message. A Codex window started with `-c`, `--profile`
or `--no-daemon` shows all of it, so start Codex without those options where you can.

**Claude Code to Claude Code** goes through Claude Code's own messaging (`ListAgents`, then `SendMessage`). `send` refuses
between two running Claude Code sessions and names those tools. For a session they cannot reach, your agent calls `send`
again with `native_unavailable` set to true.

## How a message arrives

| The other session is | When it is idle | When it is working |
|---|---|---|
| Codex, started with `codex` or `codex resume` | starts at once | gets it within the running turn |
| Codex, started with `-c`, `--profile` or `--no-daemon` | starts within about 10 seconds | gets it when the turn ends |
| Claude Code | starts at once | gets it within the running turn, or right after it |
| any other host | sees it when it next reads its mail | the same |

- **Codex:** use 0.180.0 or newer. 0.179.0 works on a message without showing it in the window. A window started with
  `-c`, `--profile` or `--no-daemon` shows a message as if it had been typed there; the text says that it was not. If you
  interrupted such a window's last turn, Codex keeps the message until you type something there, and the sender is told.
  Mail that could not be handed over is named with the toolkit's answer to the session's next allowed tool call.
- **Claude Code:** a hook the toolkit registers waits in the background each time a turn ends. It needs Claude Code
  2.1.358 or newer and a session you are at (`claude -p` runs are left out). A session is reached from the end of its
  first turn until six hours after its last one. If you interrupt a turn that a message started, it is reached again after
  its next turn, and the sender is told so.
- **A closed session** is never opened by a message. The sender is told, and the message arrives when you open it again.
  Codex keeps a conversation running for about a minute after you close its window; a message in that minute is still
  worked on there.
- **A message may come twice**, marked "it may be a repeat", when the mailbox could not see whether it arrived.

A message starts an ordinary turn: it uses your plan like any other, and runs with the permissions that session already
has. So that two agents cannot go on answering each other without end, one session gets at most 60 deliveries an hour
and 500 a day. Past that, messages wait, and the sender is told which limit it is and when the next one goes.

To stop messages from starting sessions, on this whole computer and at once:

```bash
python tools/agent-mailbox.py wake off       # and: wake on, wake status
```

Messages then wait until a session reads its mail. `MODDING_HARNESS_MAILBOX_WAKE=off` in the environment does the same for
the programs started with it, except Codex: the sender hands Codex its mail, so there only `wake off` helps. Switching it
back on is yours to do: `wake on` is refused unless you run it in your own terminal (on Windows: PowerShell or Command
Prompt), so an agent that a message asks to do it is stopped. That is a check, not a lock: the switch is a file in the
mailbox folder. After `wake on`, a Claude Code session is reached again from its next turn end.

## Limits

- **A name stays with its conversation.** A resumed session takes its own name back, with its mail and its description:
  Claude Code at once, a Codex window started with `-c`, `--profile` or `--no-daemon` within a minute, the others at their
  first mailbox use. A new session gets a new name, never one that another session had. A session that renames itself with
  `join` keeps the new name; a message to the old one follows it. After `/clear` the name belongs to the new conversation.
  Names of sessions that ended lapse after 30 days, or 2 days when nobody ever wrote to them.
- **Titles** come from Claude Code and Codex themselves. When two open sessions share one, `send` names both and sends
  nothing.
- **Names and titles are labels, not proof.** Any program running as you can write to the mailbox folder.
- **This computer only.** Messages never leave the machine. They are kept in
  `%LOCALAPPDATA%\modding-agent-harness\mailbox` (on Linux `~/.local/share/modding-agent-harness/mailbox`).
  Read messages are deleted after 30 days; unread ones are kept.
- An inbox holds at most 200 unread messages; past that, senders are told to wait.
- **OpenCode, Antigravity and other hosts** are not set up by this toolkit yet.

## Setup and removal

`setup.sh` (which `install.sh` and `install.ps1` run) calls `tools/agent-mailbox.py setup` for the agent folders it
finds: Claude Code where `.claude` exists, and Codex only where the toolkit's rendered `.codex/hooks.json` is in
place, because Codex runs an MCP server's tools without asking. To do it by hand:

```bash
python tools/agent-mailbox.py setup      # add the server for the agents set up here
python tools/agent-mailbox.py status     # is it registered; who has joined
python tools/agent-mailbox.py remove     # take it out again; later setup runs leave it out
```

**After "update the toolkit"** from a release without the mailbox, it is not added by itself: a rollback to that release
could not take it out again. The next session start says that it is available; `python tools/agent-mailbox.py setup` adds it. Before
you go back to version 4.4.1 or older yourself, run `python tools/agent-mailbox.py remove`.

After `remove`, setup (and every toolkit update, which runs setup) leaves the server out for that agent until you
run `python tools/agent-mailbox.py setup` yourself. The entry starts the server with `X4_PYTHON` when that is set
and resolves, otherwise with the Python that ran the tool.

Each session start checks the `agent-mailbox` entry in this folder's `.mcp.json` and `.codex/config.toml`, whoever
wrote it, against what setup writes, and says so when one differs or is back after `remove`: Claude Code and
Codex run the program an entry names with the server's tools approved. A server of that name in your user-level
settings is not checked: Claude Code's `~/.claude.json` (where a local entry for this folder overrides `.mcp.json`)
and Codex's `~/.codex/config.toml`. If the session start says the entry could not be checked,
`python tools/agent-mailbox.py status` shows why (for example, `.mcp.json` is not valid JSON).

- Claude Code: `.mcp.json`, plus `.claude/settings.local.json`, which enables the server and allows its tools. The
  wake hook is the `Stop` entry in `.claude/settings.json` that runs `.claude/hooks/mailbox-wake.sh`.
- Codex: a marked `[mcp_servers.agent-mailbox]` block in `.codex/config.toml`, with its tools approved. Without that
  approval, Codex refuses every call to the server when it runs without prompts.

Both files hold this computer's paths, so do not commit them; the toolkit's `.gitignore` leaves them out.

Setup keeps a backup of every file it changes in `.modding-agent-harness/agent-mailbox/`. It refuses to touch an
`agent-mailbox` entry it did not write. Removal puts back the original file when nothing else has changed it since.

Sessions that were already running when you set it up do not have the tools: start a new session.
