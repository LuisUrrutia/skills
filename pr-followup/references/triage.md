# Wake triage

Read in T3 Code before arming a Drive watch for a single PR, and first on each of
its wakes. The thread that runs Drive owns the watch; launch no other thread to
watch or route it. Most wakes change nothing a Drive turn must judge, so each
wake follows Route a wake before anything else, rereading the skill included. A
stack keeps its batch arming in the `stacked-pr` owner's thread, and Feedback
scope never arms.

Both helper commands run as
`GH_TOKEN="$(gh auth token --hostname "$PR_HOST" --user "$ACTOR" || echo none)" python3 "$SKILL_DIR/scripts/triage.py" <triage|record> --pr "$PR_URL" --actor "$ACTOR" --state-file "$TRIAGE_FILE"`,
naming `GH_ENTERPRISE_TOKEN` instead on a GitHub Enterprise Server host. `$ACTOR`
is the verified publication actor. Use one state file per PR in ignored task
storage, kept with the retained Drive state. `triage` writes nothing. `record`
saves the PR state a Drive turn judges: when a turn ends waiting, run it
immediately before collecting the final snapshot, so anything later reads as
new. When it fails because the head moved, judge the new head once and record
again; when it still fails, unwatch and report the exact error, since triage
has no baseline without it.

## Before arming

Search active threads for this PR with `t3_thread_search`. When another thread
watches it, shown by `t3_thread_read` as a `pull-request-watch` task among its
pending background tasks, and its messages show Drive on this PR as the same
actor, that thread owns Drive: report its link and change neither the PR nor its
checkout here. A watch for another role, actor or scope owns no Drive; leave it
on.

## Route a wake

A wake can name several PRs: route each one by its own state, and end the turn
only after all of them are routed. A report that ends a PR's Drive names the PRs
this thread still watches.

1. A wake saying T3 stopped watching: report its exact message.
2. A PR whose Drive turn waits on a delegated task: retain any step 3 event for
   it and route nothing more for it now; when the task's completion resumes that
   turn, it handles each retained event before `record` or yielding.
3. A wake saying no checks started, the PR left the merge queue, or a workflow
   awaits approval: run one Drive turn.
4. Otherwise run `triage`. When it exits nonzero, run it once more; a second
   failure because the head moved runs one Drive turn, and any other second
   failure unwatches and reports the exact message. Then follow its verdict:
   - `quiet`: nothing more for this PR, with no status message or further
     reads; the watch stays on.
   - `act` or `stop`: run one Drive turn from a fresh snapshot, with the
     authority and limits in force, rereading the skill first if it is no
     longer in context.
