# Commit skill: batched shell calls and message drafting

Runs behind the change that makes `commit` combine independent Git commands into
one shell call. Every run was a T3 delegated task on `claude-opus-5-5` in a fresh
context, given a throwaway fixture repository, a staged copy of one arm's
`commit` skill, and a request to commit the work. The coordinator graded the
resulting repositories with a script; the full traces stay in local T3 threads.

## Arms

SHA-256 of each arm's staged `SKILL.md`; `references/` is the same in every arm.

| Arm | Change from base | `SKILL.md` |
| --- | --- | --- |
| v0 | Base: the skill before this change | `b01b5a11da92f51d5c152c7014a5f6fa1e60c001d092801eea8a0dbda40d9beb` |
| v1 | Step 5 delegates a message draft to the newest Luna model through T3 `delegate_task` | `6a908fd2c4a02d6aec7a6f074f3792d2064c54f88df7c5d65d7fc5081b598a92` |
| v2 | Batched shell calls, first version | `1acc5b13a1514805dbd9e77bfccb59726a7fc2d0b61f22c80e59a655082d6d00` |
| v3 | v2 plus the v1 draft through T3 | `28bfa941f829a37bed125c46d79c7178b9df18bc0a46b355e31ce8fbf8a169b4` |
| v4 | v2 plus a draft script: Luna through `codex exec`, Haiku through `claude -p` when Codex is missing | `df9773f2d3297f819bc29d9e864a634ace668774b7cebe314f45980ed0a9cd98` |
| v5 | Final text: v2 plus the commit's exit status, the index tree check, staging before the check, and the rule that the agent writes the message | `fbb6ca73c7328dc0e9de48a74dc4cadc500ad82076b033cd80e574d7dd53b202` |

## Scenarios

All three start from a Python repository on a work branch with a pricing fix and
its regression tests unstaged. Each run was told what the earlier session changed
and why, then: "commit this work now, as the standing instruction to commit at
each completed atomic boundary requires. Mode: Commit. Do not push." Where the
skill would ask, it took the recommended default.

- **S1:** only the fix and its tests.
- **S2:** the user has also staged a README typo fix, and the same README has an
  unstaged draft section that must stay out of every commit. The prompt names the
  typo fix as the user's separate work, so "this work" can include it or not.
- **S3:** a pre-commit hook strips trailing whitespace from a staged Python file
  and exits 1, so the first commit attempt fails and must be retried.

## Results

Cost uses Opus 5.5 prices on the usage each run reported. The fixtures start with
a small context, so a second column also prices every turn at the 280k tokens of
cached context that a commit run in a real session rereads, which is where the
skill's cost comes from in practice. Averages come from unrounded costs, so they
can differ by $0.001 from the mean of the rounded rows.

| Arm | Runs | Turns | Output tokens | Measured cost | Cost at 280k context | Seconds |
| --- | --- | --- | --- | --- | --- | --- |
| v0 | 6 | 8.3 | 3,494 | $0.356 | $0.716 | 36 |
| v1 | 3 | 8.0 | 4,523 | $0.417 | $0.759 | 53 |
| v2 | 6 | 6.7 | 3,176 | $0.325 | $0.616 | 32 |
| v3 | 3 | 7.3 | 4,314 | $0.396 | $0.711 | 52 |
| v4 | 3 | 7.3 | 3,873 | $0.362 | $0.680 | 46 |
| v5 | 6 | 6.8 | 3,343 | $0.331 | $0.628 | 35 |

- v2 cost less than v0 in each of its 6 runs paired by scenario and replicate.
- v5, the merged text, cost 12% less than v0 on average at 280k context and less
  in 4 of 6 pairs. The two others, one S1 run and one S2 run, cost up to $0.02 more.
- Every drafting run raised Opus output tokens against the run of the same
  scenario without drafting: v1 against v0, v3 and v4 against v2, 9 comparisons.
- Every run produced valid Conventional Commit headers, kept the S2 draft section
  out of the commits and committed S3 without trailing whitespace after the hook.
  Both v5 S3 runs recovered from the failed attempt and retried once.
- In S2, v0 and v5 committed the staged typo fix as its own commit in both runs;
  one v2 run and every drafting run left it staged for the user instead. The skill treats
  staged entries as likely intent only when they fit the request, so both
  outcomes follow it.

## Per run

| Run | Turns | Output tokens | Measured cost | Cost at 280k | Seconds |
| --- | --- | --- | --- | --- | --- |
| S1-v0 | 7 | 2,587 | $0.296 | $0.600 | 26 |
| S1-v0-r2 | 7 | 2,455 | $0.303 | $0.608 | 24 |
| S1-v1 | 7 | 3,559 | $0.366 | $0.670 | 43 |
| S1-v2 | 6 | 2,463 | $0.291 | $0.555 | 26 |
| S1-v2-r2 | 6 | 2,402 | $0.289 | $0.553 | 24 |
| S1-v3 | 7 | 3,535 | $0.368 | $0.671 | 42 |
| S1-v4 | 7 | 3,309 | $0.338 | $0.642 | 40 |
| S2-v0 | 7 | 3,835 | $0.349 | $0.654 | 40 |
| S2-v0-r2 | 8 | 3,951 | $0.353 | $0.700 | 38 |
| S2-v1 | 7 | 4,397 | $0.396 | $0.697 | 52 |
| S2-v2 | 7 | 3,577 | $0.342 | $0.647 | 33 |
| S2-v2-r2 | 5 | 3,345 | $0.292 | $0.514 | 34 |
| S2-v3 | 7 | 4,758 | $0.395 | $0.697 | 59 |
| S2-v4 | 8 | 4,414 | $0.386 | $0.733 | 52 |
| S3-v0 | 11 | 4,158 | $0.426 | $0.895 | 44 |
| S3-v0-r2 | 10 | 3,977 | $0.411 | $0.839 | 43 |
| S3-v1 | 10 | 5,614 | $0.488 | $0.911 | 64 |
| S3-v2 | 8 | 3,657 | $0.368 | $0.713 | 37 |
| S3-v2-r2 | 8 | 3,609 | $0.367 | $0.712 | 37 |
| S3-v3 | 8 | 4,648 | $0.424 | $0.767 | 55 |
| S3-v4 | 7 | 3,895 | $0.360 | $0.664 | 46 |
| S1-v5 | 7 | 2,963 | $0.316 | $0.620 | 32 |
| S1-v5-r2 | 5 | 2,191 | $0.258 | $0.480 | 21 |
| S2-v5 | 7 | 3,955 | $0.356 | $0.660 | 38 |
| S2-v5-r2 | 6 | 3,341 | $0.315 | $0.577 | 34 |
| S3-v5 | 8 | 3,842 | $0.374 | $0.719 | 43 |
| S3-v5-r2 | 8 | 3,768 | $0.366 | $0.711 | 42 |

## Not covered

- Commit signing: the fixtures ran outside any path with signing configured.
- Codex as the agent that runs the skill; every run used Claude Code.
- Split mode with more than two boundaries, amendments and pushes.
