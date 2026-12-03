---
name: pr-review-followup
description: Use after pr-review leaves a PR unapproved, or when asked to follow up on a GitHub PR you reviewed, to re-review each new head into a new report until the PR is approved, merged or closed.
---

# PR review follow-up

Keep a PR you reviewed covered until it is approved: each new head gets a full
`pr-review` run, which writes a new HTML report and approves the head when the
review is clean.
When the verified `gh` actor is the PR's author, use `pr-followup` instead;
producing a review belongs to `pr-review`. This skill makes no GitHub write of
its own: it never comments, replies, resolves threads, requests changes or edits
the reviewed code. Resolve `pr-review` by registered name; when it is missing,
report the blocker instead of a tick.

All helper commands run from any directory as
`GH_TOKEN="$(gh auth token --hostname "$PR_HOST" --user "$REVIEWER" || echo none)" python3 "$SKILL_DIR/scripts/followup.py" <command> --pr "$PR_URL" --actor "$REVIEWER" --state-file "$STATE_FILE"`,
plus the arguments named below. Each prints JSON; a nonzero exit is a stopped
step to report, never a success. `begin` and `record` hold a per-state-file lock;
a busy one exits without changing state, so retry it after the owner finishes.
Keep the adjacent `.lock` file in place while the follow-up is active.

Bind every `gh` call to the reviewer with that prefix, naming
`GH_ENTERPRISE_TOKEN` instead of `GH_TOKEN` on a GitHub Enterprise Server host.
Its `none` fallback makes a failed lookup fail instead of using another account.
Run `gh auth token` only inside the binding. Never run `gh auth switch`, `login`
or `logout`: every session on the machine shares the active account.

## Start the follow-up

1. Resolve the PR URL, its host (`$PR_HOST`) and target repository, and the
   reviewer actor: explicit user direction, or the path-effective Git email
   matched to an authenticated `gh` account. Ask only when the identity stays
   ambiguous. Under the binding, `gh api --hostname "$PR_HOST" user --jq .login`
   must print the reviewer; otherwise stop and report the blocker.
2. Choose one state file per PR and set of limits, such as no approval, in the
   reviewed project's permitted scratch area, so a follow-up never reads a review
   recorded under other limits. It is bound to that PR and reviewer and holds the
   recorded review and its reports. Reuse an active follow-up for this PR,
   reviewer and limits, with its state file and waiting, instead of starting
   another; in T3 Code, find it as [triage.md](references/triage.md) says before
   arming. A
   status question without a follow-up request gets the `state` report only: no
   waiting and no writes, and an armed watch stays on.
3. If `pr-review` just reviewed the current head, `record` it from that run (step
   3 of a tick); otherwise the first tick performs the full review.
4. Run the first tick immediately; [cadence.md](references/cadence.md) says how
   to wait between ticks on this host. In T3 Code, a watch wake first follows
   [triage.md](references/triage.md), which decides whether it runs a tick.

## Run one tick

1. **Read the state** with `state`. It reports the PR author, state, head,
   base branch and merge-base; the recorded review of that comparison, if any,
   with whether it was complete and clean and its counts of standing required
   findings and open questions; whether a review is in progress; whether the
   reviewer's latest formal review approves this head (`done`; an approval the
   follow-up recorded only under another base branch or merge-base does not
   count), whether the reviewer has an unsubmitted review, holds a
   clean review the approval refused (`clean_unapproved`), or an approval whose
   outcome stayed uncertain (`approval_uncertain`); and every report path so far. State from a follow-up that predates reports never counts as a review.
2. **Stop or wait.**
   - `done`, or a merged or closed PR: report the outcome and the latest report
     path.
   - A review in progress on this comparison: report it in one line; it is
     not started twice.
   - A review that covers this comparison: report it in one line. An
     incomplete one waits for the user, who may ask to run it again; an
     uncertain approval waits for the user to check the PR's reviews.
3. **Review the new head.** Run `begin --head "$HEAD"` and keep the `run` it
   returns. A refused `begin` means another run holds this comparison: report
   it in one line and do not run `pr-review`. Otherwise run `pr-review` as a
   full review of the current head, with the reviewer as its intended actor
   under the same binding, the directory of the previous report as its report
   directory, and word that this follow-up runs it. An unsubmitted review of
   the reviewer does not stop the review; it blocks only the approval. Then
   `record --snapshot "$SNAPSHOT" --complete "$COMPLETE" --clean "$CLEAN"
   --standing "$STANDING" --questions "$QUESTIONS" --report "$REPORT" --run
   "$RUN" --outcome "$OUTCOME"` with the snapshot path, report path, the
   report's final outcome status and the results that run returned;
   without `--run`, as for a review `pr-review` handed over, it releases only
   claims on the same comparison. A run that outlived the in-progress window
   and records after a newer run of its comparison keeps only its report path
   and returns `recorded_current` false. `--complete` is
   true only when both engines succeeded and existing feedback was read
   completely; `--clean` is pr-review's clean verdict, which also needs full
   coverage of every changed path; `--standing` counts the supported required
   findings that still stand, accepted deferrals aside; `--questions` counts
   open decisive questions. A run that fails before its report renders is
   reported once. A scheduled tick retries it after the in-progress window; in
   the T3 Code watch, which has no timer, it waits for a new invocation, and
   `begin` retries it sooner when the user asks.
4. **Report the tick** in the user's language: the new report's absolute path,
   whether the head was approved and, when not, why, and what changed since the
   previous report. Then keep or stop waiting as cadence.md describes.
