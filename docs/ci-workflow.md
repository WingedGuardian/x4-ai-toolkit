# Development CI

CI uses the [core-owned policy](https://github.com/WingedGuardian/modding-agent-harness/blob/46c63a552311fe17a3a9eec888dfbbd505f7e2f7/CONTRIBUTING.md),
pinned independently of the runtime harness revision.

Develop in a draft PR. Draft updates run Python syntax, lock freshness, workflow
contracts and identifier scans. The merge qualification check deliberately stays
blocked while full testing is deferred; green fast checks are not full
qualification.

Mark the PR ready to request the full jobs: `tests` on Windows and Linux, the
cold-clone and cold-archive verifications, the installed-copy suite, the
eight hook mutation shards and the update rehearsal. Further code updates
require fresh qualification. Default-branch pushes and manual dispatch retain
full testing. The historical `ci/**` push procedure is replaced by a draft/ready
PR or manual dispatch; do not dispatch a duplicate of the same PR run.

Each repository has an independent full-run queue that retains started requests.
X4 retains its Windows/Linux `tests` matrix and the four jobs split out of it,
including every original check and platform refusal; the full gate requires all
five and the update rehearsal. Fast draft checks remain independent of the full-run queue.

Retry failed jobs on the same revision while retaining original failures and
passing legs. Reports bind the source head and tested merge candidate and show
queue time separately from execution time. Missing or skipped required jobs
cannot qualify a ready PR. Mutation gates, skip ceilings and failure thresholds
are preserved. CI does not certify the installed game-dependent gates.

## Update rehearsal

`scripts/rehearse-update.py` tries the next release the ways users get it. The
published release updates itself to the commit under test and rolls back, the
commit's installer runs over that release under bash, PowerShell 7 and Windows
PowerShell 5.1, and a first install starts every console tool. Every updated
file is compared with a fresh install. It finds the published release on GitHub
and checks its hash, so no version is written down. Its docstring lists what it
does not cover.

Run one case locally with
`python scripts/rehearse-update.py --work <new folder> update-separate`.
`--from v4.3.2` starts from an older release: do that before a release for every
version that many users still have.

## Maintainer pre-push checks

Keep the identifier history scan and the current-tree scan in the hook. They
must pass before the local test gate or reuse of prior qualification. The
shared core's `ci/prepush.py qualify WingedGuardian/x4-ai-toolkit REMOTE_URL`
can examine the original ref updates for a single new release tag. For every
other push, run `ci/prepush.py run "$gate" --root .` from the
X4 checkout with the reviewed core helper. Measure the focused gate before
adopting its 2 GiB fallback budget. This leaves the machine reserve and the
GitHub release gates in place.
