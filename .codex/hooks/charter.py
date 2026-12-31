"""Session charter and ledger through the pinned shared core.

`prompt` (UserPromptSubmit) records a session's first prompt as its origin and prints the ledger's per-prompt
inventory; `session-start` (SessionStart, every source including `compact`) prints the charter and the open ledger.
Never fails the session.

`prompt` always asks the core, also for a session without a ledger: the core then asks for the session's goal.
A hook-only game-root deployment keeps tools/ in its configured external toolkit (X4_TOOLKIT), as save_policy._batch
does: the core is loaded from there, while the charter stays in the hook's own project.
"""
from pathlib import Path
import os
import sys

sys.dont_write_bytecode = True

def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    mode = argv[0] if argv else "session-start"
    workspace = Path(__file__).resolve().parents[2]
    raw = sys.stdin.buffer.read(1 << 20)
    try:
        import io
        import save_policy
        core_root = workspace if (workspace / "tools/modding_harness").is_dir() else Path(
            os.environ.get("X4_TOOLKIT") or workspace)
        core = save_policy.core(core_root, "charter")
        sys.stdin = io.TextIOWrapper(io.BytesIO(raw))
        return core.main([mode, "--workspace", str(workspace)])
    except Exception:                         # noqa: BLE001 -- a missing or broken core must not fail the session
        if mode != "prompt":
            sys.stdout.buffer.write(b"SESSION CHARTER: NOT INJECTED -- the pinned shared core could not be loaded.\n")
        return 0


if __name__ == "__main__":
    # charter.sh starts this isolated (-I): the lazy `import save_policy` needs its own directory.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    raise SystemExit(main())
