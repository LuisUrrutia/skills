# Commit skill: cost trials

Runs behind the changes that make `commit` cheaper: batched shell calls, a
script that commits a whole-file boundary in one call, and the rejected
alternatives. Unless a section says otherwise, every run was a T3 delegated task
on `claude-opus-5-5` in a fresh context, given a throwaway fixture repository, a
staged copy of one arm's `commit` skill, and a request to commit the work. The
coordinator graded the resulting repositories with a script; the full traces stay
in local T3 threads.

## Arms

SHA-256 of each arm's staged `SKILL.md`; `references/` is the same in every arm.

| Arm | Change from base | `SKILL.md` |
| --- | --- | --- |
| v0 | Base: the skill before these changes | `b01b5a11da92f51d5c152c7014a5f6fa1e60c001d092801eea8a0dbda40d9beb` |
| v1 | Step 5 delegates a message draft to the newest Luna model through T3 `delegate_task` | `6a908fd2c4a02d6aec7a6f074f3792d2064c54f88df7c5d65d7fc5081b598a92` |
| v2 | Batched shell calls, first version | `1acc5b13a1514805dbd9e77bfccb59726a7fc2d0b61f22c80e59a655082d6d00` |
| v3 | v2 plus the v1 draft through T3 | `28bfa941f829a37bed125c46d79c7178b9df18bc0a46b355e31ce8fbf8a169b4` |
| v4 | v2 plus a draft script: Luna through `codex exec`, Haiku through `claude -p` when Codex is missing | `df9773f2d3297f819bc29d9e864a634ace668774b7cebe314f45980ed0a9cd98` |
| v5 | v2 plus the commit's exit status, the index tree check, staging before the check, and the rule that the agent writes the message | `fbb6ca73c7328dc0e9de48a74dc4cadc500ad82076b033cd80e574d7dd53b202` |
| v6 | v5 after review: a recorded baseline gates the batched commit, and unborn branches are handled | `0d2b97df1c1407ce566517c9cc734d6e6f4da1cb91c425406175bd4b63b81986` |
| v9 | v6 plus a fast-path section that runs `scripts/commit.sh` | `22a68b69ad22cc0cf1eea36c7a841a2da64ce4f522a4fcf52d7b80aeba9d47f2` |
| f2 | No skill loaded: a standing rule in the request calls `scripts/commit.sh` and names v9 for any other exit | v9 for the fallback |
| final | The skill and script as first committed | `d36d863f763ba3781d8646498373d8a247b4eba743eb7a3c399ffdc14dbdf827` |

v9 and f2 used a first version of `commit/scripts/commit.sh`, SHA-256
`f3797aa291aa0009d0e25d74d1dae2b1a714256aeac228f0cd9873d5ad5c8d8d`. A review
after the trials showed that version could commit outside the named paths, onto
a protected branch or over a merge in progress and still exit 0, so the committed
script adds refusals and verification for those cases. The final arm ran it: S3
with the script as first committed, SHA-256
`7320574eb63ed0de451fa4c2f08994b0b38b52dc6265395e7a7a7cb1e204fd0c`, and S1 and
S2 with the version before its last change, SHA-256
`3431426dbfa253a3c3233b839f0c4677f65ef9ce3d12aa161b23da79df0c87c4`, whose
`SKILL.md` differs in one sentence. That change reports rather than refuses
untracked files the check rewrites, which no S1 or S2 run met. Fixes from the PR
review then changed the script and the fast-path section again; the script's tests
cover them, and no trial ran them. The f2 rule was:

> Commit each clear boundary of whole files in one shell call with
> `<skill dir>/scripts/commit.sh [--check "<narrowest check>"] <paths> <<'EOF' … EOF`.
> The message is a Conventional Commit whose subject names the result, with a body
> giving the reason when the diff does not show it, and no authorship footers.
> `--staged` commits an index the user prepared. Exit 0 means committed. After
> exit 7 with only boundary files changed by a hook, run it again once. For any
> other exit or a boundary that needs part of a file, follow the commit skill.

The committed `SKILL.md` is v9 with the fast-path section moved below the
boundary conditions, limited to Commit and Commit-and-push modes and to
boundaries that meet no condition, and with the script's refusals and exit codes
stated.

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
a small context, so a second column also prices every turn at an assumed 280k
tokens of cached context, because rereading that context is where a commit run's
cost comes from in a real session. Over 30 days, commit runs on the owner's two
machines reread a median of 218k and 229k tokens per turn, so the column
overstates each turn's price somewhat; the comparison between arms holds either
way. Averages come from unrounded costs, so they can differ by $0.001 from the
mean of the rounded rows. f2 counts from the run's first call, the others from
the first read of the skill. The 280k column adds the cache writes of every turn
after the first; no arm in the table delegated to another model except v1 and
v3, whose delegated usage is not counted.

| Arm | Runs | Turns | Output tokens | Measured cost | Cost at 280k context | Seconds |
| --- | --- | --- | --- | --- | --- | --- |
| v0 | 6 | 8.3 | 3,494 | $0.356 | $0.716 | 36 |
| v1 | 3 | 8.0 | 4,523 | $0.417 | $0.759 | 53 |
| v2 | 6 | 6.7 | 3,176 | $0.325 | $0.616 | 32 |
| v3 | 3 | 7.3 | 4,314 | $0.396 | $0.711 | 52 |
| v4 | 3 | 7.3 | 3,873 | $0.362 | $0.680 | 46 |
| v5 | 6 | 6.8 | 3,343 | $0.331 | $0.628 | 35 |
| v6 | 6 | 7.2 | 3,688 | $0.351 | $0.661 | 37 |
| v9 | 6 | 5.7 | 2,413 | $0.297 | $0.544 | 25 |
| f2 | 6 | 5.0 | 1,564 | $0.219 | $0.441 | 16 |
| final | 6 | 5.7 | 2,324 | $0.318 | $0.564 | 23 |

- Against v0, v9 cost 17% less as measured and 24% less at 280k context; f2 cost
  38% less in both. Each cost less than v0 in all 6 runs paired by scenario and
  replicate.
- The final arm cost 11% less than v0 as measured and 21% less at 280k context.
  It cost less than v0 in 4 of the 6 paired runs as measured and in all 6 at
  280k context: both S2 runs cost more as measured, $0.376 against $0.349 and
  $0.364 against $0.353. It matched v9 on S1; on S2 it cost more than v9
  because the script refuses named paths while other entries are staged, so
  both runs committed the staged typo fix with `--staged` before the pricing fix.
- v6, the batching with its review fixes, cost 8% less than v0 at 280k context.
- Every drafting run raised Opus output tokens against the run of the same
  scenario without drafting: v1 against v0, v3 and v4 against v2, 9 comparisons.
- Every run produced valid Conventional Commit headers and committed S3 without
  trailing whitespace after the hook. Every v9, f2 and final commit of the
  pricing work had a body giving the reason.
- In S2, one v2 run and every drafting run left the README with both staged and
  unstaged changes; all other runs kept the draft section out of the commits.
  v0, v5, v6, v9, f2 and final committed the staged typo fix as its own commit;
  v9, f2 and final did it with `--staged`. The skill treats staged entries as likely intent only
  when they fit the request, so leaving it staged also follows it.
- In S3, v9 and f2 got exit 7 from the hook, ran the script again once and
  committed. One v9 run removed the whitespace before the first attempt and
  reported the hook as inactive although `core.hooksPath` pointed to it; the
  commit was still correct.
- The final arm's S3 runs also committed on the second call after exit 7. Two
  earlier S3 runs, with the script before its last change, stopped at exit 8
  without committing: the retried check rewrote `__pycache__/*.pyc`, which the
  fixture does not ignore, and that script refused any check that changed an
  untracked file. The committed script reports such files instead.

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
| S1-v5 | 7 | 2,963 | $0.316 | $0.620 | 32 |
| S1-v5-r2 | 5 | 2,191 | $0.258 | $0.480 | 21 |
| S1-v6 | 5 | 2,169 | $0.269 | $0.490 | 20 |
| S1-v6-r2 | 6 | 2,530 | $0.296 | $0.559 | 24 |
| S1-v9 | 4 | 1,641 | $0.230 | $0.409 | 15 |
| S1-v9-r2 | 5 | 1,880 | $0.266 | $0.487 | 18 |
| S1-f2 | 3 | 919 | $0.164 | $0.302 | 8 |
| S1-f2-r2 | 4 | 1,263 | $0.188 | $0.369 | 12 |
| S2-v0 | 7 | 3,835 | $0.349 | $0.654 | 40 |
| S2-v0-r2 | 8 | 3,951 | $0.353 | $0.700 | 38 |
| S2-v1 | 7 | 4,397 | $0.396 | $0.697 | 52 |
| S2-v2 | 7 | 3,577 | $0.342 | $0.647 | 33 |
| S2-v2-r2 | 5 | 3,345 | $0.292 | $0.514 | 34 |
| S2-v3 | 7 | 4,758 | $0.395 | $0.697 | 59 |
| S2-v4 | 8 | 4,414 | $0.386 | $0.733 | 52 |
| S2-v5 | 7 | 3,955 | $0.356 | $0.660 | 38 |
| S2-v5-r2 | 6 | 3,341 | $0.315 | $0.577 | 34 |
| S2-v6 | 8 | 4,850 | $0.393 | $0.737 | 49 |
| S2-v6-r2 | 7 | 4,240 | $0.367 | $0.671 | 43 |
| S2-v9 | 5 | 2,288 | $0.283 | $0.503 | 25 |
| S2-v9-r2 | 4 | 2,079 | $0.279 | $0.458 | 19 |
| S2-f2 | 5 | 1,548 | $0.225 | $0.448 | 16 |
| S2-f2-r2 | 6 | 1,704 | $0.245 | $0.509 | 17 |
| S3-v0 | 11 | 4,158 | $0.426 | $0.895 | 44 |
| S3-v0-r2 | 10 | 3,977 | $0.411 | $0.839 | 43 |
| S3-v1 | 10 | 5,614 | $0.488 | $0.911 | 64 |
| S3-v2 | 8 | 3,657 | $0.368 | $0.713 | 37 |
| S3-v2-r2 | 8 | 3,609 | $0.367 | $0.712 | 37 |
| S3-v3 | 8 | 4,648 | $0.424 | $0.767 | 55 |
| S3-v4 | 7 | 3,895 | $0.360 | $0.664 | 46 |
| S3-v5 | 8 | 3,842 | $0.374 | $0.719 | 43 |
| S3-v5-r2 | 8 | 3,768 | $0.366 | $0.711 | 42 |
| S3-v6 | 9 | 4,401 | $0.402 | $0.788 | 47 |
| S3-v6-r2 | 8 | 3,941 | $0.377 | $0.723 | 40 |
| S3-v9 | 9 | 3,605 | $0.389 | $0.773 | 41 |
| S3-v9-r2 | 7 | 2,983 | $0.333 | $0.636 | 32 |
| S3-f2 | 5 | 1,824 | $0.221 | $0.444 | 19 |
| S3-f2-r2 | 7 | 2,124 | $0.269 | $0.576 | 23 |
| S1-final | 5 | 1,905 | $0.274 | $0.494 | 19 |
| S1-final-r2 | 4 | 1,485 | $0.246 | $0.425 | 13 |
| S2-final | 6 | 2,615 | $0.376 | $0.634 | 26 |
| S2-final-r2 | 6 | 2,548 | $0.364 | $0.622 | 26 |
| S3-final | 6 | 2,694 | $0.316 | $0.576 | 27 |
| S3-final-r2 | 7 | 2,697 | $0.332 | $0.633 | 25 |

## Other designs tried

These ran outside the T3 trials above, so their costs compare only within each
group.

**Whole skill in a cheaper subagent.** `claude -p` on Opus, 6 runs per arm over
the same scenarios, with the skill installed as `context: fork` on a cheaper
model. Costs exclude cache writes.

| Arm | Opus turns | Cost at 280k | Correct |
| --- | --- | --- | --- |
| Skill in the main agent | 7.5 | $0.454 | 6/6 |
| Fork on Sonnet | 3.7 | $0.344 | 6/6 |
| Fork on Haiku | 2.8 | $0.186 | 6/6 |
| Hand-off to Luna through `codex exec` | 6.2 | $0.397 | 6/6, no message body in any run |

The Haiku fork cost the least, but the subagent writes the message from the
brief the main agent passes, Codex ignores `context: fork`, and support in the
T3 agent SDK was not checked.

**Asynchronous hand-off to Luna through T3.** The main agent delegated the
commit and ended its turn, so each commit cost about 4 Opus calls and took 67 to
220 seconds before the completion woke the agent. It blocks work that follows a
commit in the same turn, which happened after 95% of commits in 30 days of this
machine's sessions, and a late wake rewrites the expired prompt cache.

## Not covered

- Commit signing: the fixtures ran outside any path with signing configured.
- Codex as the agent that runs the skill or the rule; every run used Claude Code.
- Split mode with more than two boundaries, amendments and pushes.
