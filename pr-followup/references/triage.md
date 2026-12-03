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
pending background tasks, that thread owns Drive: report its link and change
neither the PR nor its checkout here.

## Route a wake

1. A wake saying T3 stopped watching: report its exact message and end the turn.
2. While a Drive turn in this thread waits on a delegated task, end the wake's
   turn in one line, naming any step 3 event; the task's completion resumes that
   turn, whose `record` and final snapshot cover this wake.
3. A wake saying no checks started, the PR left the merge queue, or a workflow
   awaits approval: run one Drive turn.
4. Otherwise run `triage`. When it exits nonzero, run it once more; a second
   failure unwatches and reports the exact message. Then follow its verdict:
   - `quiet`: end the turn without a status message and with no further reads;
     the watch stays on.
   - `act` or `stop`: run one Drive turn from a fresh snapshot, with the
     authority and limits in force, rereading the skill first if it is no
     longer in context.
