---
name: commit
description: "Git commits: use for preparation, creation, message guidance, or requested pushes."
---

# Commit

Create verified Conventional Commits, one atomic boundary at a time, using the
existing checkout and branch. Ground state and completion claims in fresh Git
evidence, including claims from earlier assistant messages.

## Modes

Resolve authority from the active request, standing user instructions and
authorized caller. A commit request alone authorizes neither pushing nor PR work.

| Mode | Action |
| --- | --- |
| Commit | Commit after applicable checks pass |
| Commit-and-push | Verify all intended commits, then publish within existing authority |
| Proposal | Stage the boundary and propose its message without committing |
| Amend | Apply the [current-task conditions](references/hooks-and-amend.md#amend-an-existing-commit) before amending |
| Split | Repeat the complete workflow for every clear atomic intent |

Preparing, reviewing or suggesting a commit selects Proposal mode. For material
ambiguity in boundaries, order, grouping or authority, ask one concise question
with concrete options and a recommended default.

Each boundary ends `committed`, `amended`, `proposed`, `blocked` or `refused`.
Stop changing that boundary; after a verified commit or amendment, continue the
next clear boundary from a fresh baseline. `pushed` ends a published run.

## Resolve boundaries before writing

Inspect these conditions before staging; use existing authority and repository
evidence, asking only when they leave a material decision unresolved:

- Secret-looking paths/content: `.env*`, keys, certificates, tokens, credentials,
  databases and obvious secret names.
- Independent or out-of-scope concerns, including changes that cannot be
  described in one or two sentences.
- Ambiguous staged and unstaged edits in the same file.
- `main` or `master`, unless the user explicitly wants to commit there.
- Unrequested publication, destructive Git actions, out-of-scope dependency or
  package-manager changes, or an amendment outside the linked conditions.

Inspect generated files, dependencies, lockfiles and binaries; their presence or
size alone requires no approval. Treat existing staged entries as likely intent,
including them only when coherent with the request. Branch-history rewrites
belong to their authorized workflow.

## Fast path

In Commit or Commit-and-push mode, when a boundary is whole files with one
purpose and none meets a condition above, skip steps 1-6 for it. Read its staged
and unstaged diffs first unless this conversation already shows them; the
script commits every named file as it is on disk. Write the message by the step
5 rules, then run:

```sh
<this skill's directory>/scripts/commit.sh [--check "<narrowest check>"] <paths> <<'EOF'
<message>
EOF
```

Give the narrowest read-only check covering the boundary, or report why none
exists. The script refuses a detached `HEAD`, an operation in progress, index
entries outside the paths, a path with both staged and unstaged changes and a
file name with a tab or newline. It refuses `main` or `master` unless
`COMMIT_ALLOW_MAIN=1` records that the user wants the commit there, and subjects
outside the default Conventional Commit types. It verifies the branch, sole
parent, tree, committed paths, message and unstaged work.
`--staged` instead commits the whole index the user prepared, when all of it fits
the request.

Exit 0 means committed; report its line and the untracked files it lists as
new or changed by the check, then continue at step 7. Exit 7 means a hook failed the attempt and changed only
files inside the paths, which are unstaged again; run the same command once
more. Exit 8 means a commit, a branch or `HEAD` move, or a change to other work
happened: do not retry, push or continue with the workflow below; report the
printed state and inspect it under
[hooks and amend](references/hooks-and-amend.md). Exit 9 means the attempt
failed without a clear hook edit to the named files: inspect it under the same
reference before any other commit attempt. Any other exit and boundaries that
need part of a file, an amendment or a decision from the user go through the
workflow below. Run several boundaries in sequence only while each one exits
0.

## Workflow

### 1. Choose the boundary

Establish `HEAD` (or an unborn branch), branch, worktree/index state, recent message
style and changed paths in one shell call. Each tool call rereads the whole
conversation, so combine independent commands; when the changed set is small, add
the step 2 diffs to the same call:

```sh
git rev-parse HEAD
git branch --show-current
git status --short
git log --oneline -5
git diff --name-only
git diff --cached --name-only
```

Split by independently understandable intent and reversibility. Keep behavior,
regression tests and required schema/generated output together. Separate mechanical
cleanup when each part stays coherent. Order dependencies into working revisions,
explaining necessary dependencies in commit bodies. File types and arbitrary
line quotas do not define boundaries.

Continue when the repository state is known and one coherent, reviewable boundary
is selected; present an ambiguous boundary for the user's decision.

### 2. Inspect its diffs

Read `git diff -- <path>` and `git diff --cached -- <path>`. Account for every
hunk, including unstaged edits in staged files. Identify all excluded changes as
preserved work. Continue when every selected hunk is understood and every
pre-existing index entry has an explicit inclusion or preservation decision.

### 3. Stage intentionally

Stage only selected files or hunks; patch-stage clear boundaries automatically.
Ask before staging ambiguous hunks. Use `git restore --staged <path>` or its patch mode
only to correct this boundary.

Preserve unrelated work in the worktree and index. Before excluding index entries,
save their exact blobs, modes and deletions; restore them after the commit without
staging their unstaged hunks. An isolated index is an option.

Inspect the final index. Commit that index without a trailing path list:
`git commit -- <paths>` can capture unstaged content after hunk staging.
Continue when the index contains the complete boundary alone and excluded work
remains recoverable in its original state. When the boundary is whole paths and
the index held nothing else, stage it, print `git diff --cached --stat` and run the
step 4 check in one shell call, chained with `&&` so the check runs only after
staging succeeds. After hunk staging or with other index entries, read the staged
patch before running the check.

### 4. Validate the index

Run the narrowest read-only check covering the staged boundary: a targeted test,
formatter check, lint, typecheck, syntax check or build slice. When none exists,
report `Validation: not run, <reason>`.

Diagnose failures; repair and recheck within the enclosing task's authority.
Otherwise report the exact failure and needed decision. A failed check does not
satisfy the prerequisite. Run formatters, generation or lockfile updates only
when required by the authorized change and repository workflow; inspect their
full output before staging.

Continue only after a covering check passes or a specific reason no check exists
is recorded.

### 5. Generate the message

Write the message yourself; do not hand the draft to another model, subagent or
CLI. The staged diff proves what changed; the request, linked issue and supplied
context establish why. Recent commits supply style, not facts.

Use Conventional Commits for proposals and commits:
`<type>[(<scope>)][!]: <imperative summary>`. Follow the repository's type set;
otherwise use `build`, `chore`, `ci`, `docs`, `feat`, `fix`, `perf`, `refactor`,
`revert`, `style` or `test`. Choose by effect, not file extension: build/dependencies,
CI, performance and reversals use their corresponding types. Use a stable,
boundary-specific scope consistent with local style, or omit it when unhelpful.
Every breaking change needs both `!` and a `BREAKING CHANGE:` footer stating what
breaks and what callers must change.

**Subject:** name the concrete result, including the rule or behavior established
by documentation or instructions. Keep it short, imperative and without a period.
Its promise must fit the diff, including partial work; verify any claimed audience,
measurement or outcome. Replace vague editorial verbs with the actual effect:
`feat(pr): verify PR claims against code and tickets`, not `sharpen review workflow`.
Remove the prefix mentally: if the remainder fits unrelated diffs, rewrite it.
If evidence leaves materially different promises plausible, offer two or three
options with tradeoffs and ask once.

**Body:** optional for obvious small commits; include it for breaking changes,
migrations, non-obvious fixes, tradeoffs or multi-file relationships the subject
cannot preserve. Put the reason before the change; short `Why` and `Changes`
sections are a fallback. Keep decision-relevant details; validation and risk
belong in the report. Apply `communicate-clearly` when available, preserving
technical precision. Include no `Co-authored-by` or other authorship footers.

Continue when every promise is supported, the subject identifies this boundary
and the body preserves necessary context.

### 6. Commit, amend or propose

For a proposal, report the staged boundary, message and index changes; create no
commit. For an amendment, first read
[hooks and amend](references/hooks-and-amend.md).

Immediately before each commit attempt, record exact `HEAD`, short status, intended
message and staged diff. Keep the boundary fixed through retries. Commit after
staging and validation, using `git commit -F <file>` for any body or multiline
message; `-m <subject>` is only for a subject alone. Run hooks; never bypass them
with `--no-verify`.

Record that state, commit and run the first post-attempt checks in one shell call.
The index tree and a hash of the unstaged diff stand for the staged and unstaged
patches; the commit runs only when both were recorded, and its exit status is
printed because the commands after it succeed either way:

```sh
set -o pipefail; ref=$(git symbolic-ref -q HEAD); base=$(git rev-parse --verify -q HEAD); tree=$(git write-tree) &&
  unstaged=$(git diff --no-ext-diff --no-textconv --no-relative --ignore-submodules=none --submodule=diff --binary | git hash-object --stdin) &&
  echo "baseline ${ref:-detached} ${base:-unborn} tree $tree unstaged $unstaged" &&
  git --no-optional-locks status --short && [ "$(git symbolic-ref -q HEAD)" = "$ref" ] &&
  git commit -F <file>; echo "commit exit $?"
git symbolic-ref -q HEAD; git log -1 --no-show-signature --format='%H %P %T%n%B' --stat
unstaged=$(git diff --no-ext-diff --no-textconv --no-relative --ignore-submodules=none --submodule=diff --binary | git hash-object --stdin) &&
  echo "unstaged $unstaged" || echo "unstaged hash failed"
git status --short; git diff --cached --stat
```

A clean attempt shows exit 0, the baseline branch, the recorded tree as the
commit's tree, the baseline as its only parent, the same unstaged hash and nothing
staged. Otherwise read the
full staged and unstaged diffs before the hooks reference decides.

After every attempt inspect `HEAD`, its parents, full message, stat, diff from the
baseline, short status, and staged/unstaged boundary diffs. For an unborn baseline,
inspect the new root directly. A new commit must have exactly one new `HEAD`,
with the baseline as its sole parent, or no parents for an unborn baseline.
Its message and boundary must match, and outside work must be preserved.
Expected pre-existing residual changes are not a blocker.

When hooks change files, an attempt fails, or those checks disagree, read
[hooks and amend](references/hooks-and-amend.md) before staging, retrying or
declaring success. Continue only after every parent, message, boundary and residual
state check passes, or report the precise blocked/refused state.

### 7. Publish when authorized

In Commit-and-push mode, after verifying every intended commit, read and execute
[publication](references/publication.md). Otherwise report the boundary results.
When the request or standing instructions also require PR work, continue with
`pr`, passing the verified commit state and existing authority.

## Output

Report only verified states. For each boundary include:

- **Status:** `committed`, `amended`, `proposed`, `blocked` or `refused`.
- **Commit:** short hash and message when created; proposed message when available.
- **Boundary:** what was included or proposed; when step 4 fails, identify the
  staged behavior or paths.
- **Validation:** exact command/result, or not run with reason.

For completed commits, also give the branch, post-commit verification of `HEAD`,
parent, message, committed diff, index and residual worktree; remaining changes;
push status/command/result; and PR handoff or not requested. A published run adds
overall status `pushed`.

For proposals, blockers, failed validation or risky state, also report index
changes, exact blocker, failed command, concise error and needed decision when
applicable.
