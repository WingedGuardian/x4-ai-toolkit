# Codex profile edit approval

Routine updates to the configured profile's root `content.xml` are advisory,
following the user's October 28, 2026 ruling: installing/enabling a mod does not
need an additional fingerprint confirmation. This does not authorize unsolicited
mod changes. Backups still run. Deleting the file, other profile settings, saves,
and nested or redirected lookalikes retain their existing protection. Shell
commands touching the profile remain conservative; use the normal patch tool.
The exact-grant mechanism below applies to other eligible profile XML edits.

Codex's adapter renders ordinary confirmation requests as blocking denials.
Previously no reply could satisfy a non-save profile request. The adapter now
offers an exact, single-use approval for one `apply_patch` update of one existing
non-save XML file within the configured profile. Shell commands, adds, deletes,
moves, multi-file edits, saves, other asks and hard denials remain unchanged.

The hook prints the patch and `PROFILE_EDIT_APPROVAL <digest>`. The digest binds
the session, canonical target, operation, current complete file bytes and exact
patch bytes. Only a matching native human message read through the shared
qualified Codex transcript reader can authorize it. A native async reply may
instead select `Approve this exact edit once` when its question contains that
exact approval line. Agent messages, tool output, summaries and generic yeses
cannot authorize the operation. There is no caller-supplied approval flag.

Backups must succeed before an exclusive consumption receipt is created under
the toolkit's private `.claude/profile-approvals/`. Replays and concurrent duplicate
consumers fail closed. Grants expire after 24 hours. Each receipt binds the native
human message ID as well as the edit. A crash or failed tool consumes that grant;
a fresh explicit human reply can authorize a retry. State errors refuse. The
profile is rehashed before consumption.

Limitations: this is transcript evidence, not an OS boundary against an actor with
write access to the host transcript or receipt store. The hook cannot lock a file
against unrelated writers between approval and the host's actual patch operation.
Unit tests do not prove host enforcement. Changed hook deployment still needs
the host's supported trust workflow and an actual native-hook check.

Existing prose approvals are not retroactively converted into hash-bound grants.
This protocol changes neither save preservation nor the shared bulk-save reader.

## Temporary X4 test context approval

The native Codex hook can also authorize one disposable-profile run's file
operations. The reviewed plan binds the session and run, the selected test
profile's complete ordinary and temporary `config.xml` hashes, an absent
fixture's exact path and hash, and the fixture's recovery destination. The
only profile transformation in this plan disables autosave and restores
those original bytes after test closure. The normal profile and official DLC
are outside this scope.

In PowerShell, with a reviewed toolkit outside the installation, invoke its
approval program with the exact manifest path. Use absolute paths with
single quotes:

```powershell
& 'C:/path/to/python.exe' -B 'C:/path/to/toolkit/tools/x4_harness/context_approval.py' request 'C:/path/to/approval-plan.json'
```

The native hook prints `X4_TEST_CONTEXT_APPROVAL <digest>`. Reply with that
exact line after reviewing the operations and then repeat the request.
Only the qualified human message in that session can issue the receipt.
The receipt does not grant permission to start X4. The approved runner
reserves it once before enqueueing with separate launch consent. The
runner still evaluates the exact file operations and accepts only the two
known profile-write and fixture-move confirmation results covered by the
receipt. Other guard results retain their usual handling.

The queue and journal bind the reservation to one run. The guard cannot
prove the effect of a file operation from session evidence. The Windows
test context checks the approved publication at staging, before startup and
under the exclusive handle at restore time. An overlapping file change stays
live for reconciliation. The native receipt directory is guarded against
agent edits. These receipts are host evidence within the existing guard
trust model.

Official host reference: [OpenAI Hooks documentation](https://learn.chatgpt.com/docs/hooks),
checked October 28, 2026, still documents PreToolUse `ask` as unsupported. The
adapter therefore retains its native deny transport instead of returning `ask`.
