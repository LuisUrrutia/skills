# Wake triage

Read in T3 Code before arming the watch, and first on each of its wakes. The
thread that runs the follow-up owns the watch; launch no other thread to watch
or route it. Most wakes change nothing a tick must judge, so each wake follows
Route a wake before anything else, rereading the skill included.

## Before arming

Search active threads for this PR with `t3_thread_search`. When another thread
watches it, shown by `t3_thread_read` as a `pull-request-watch` task among its
pending background tasks, and its messages show this follow-up as the same
reviewer under the same limits, that thread owns the follow-up: report its link
and answer here only status questions. A watch for another role, actor or limits
owns no follow-up; leave it on.

## Route a wake

A wake can name several PRs: route each one by its own state, and end the turn
only after all of them are routed. A report that ends a PR's follow-up names the
PRs this thread still watches.

1. A wake saying T3 stopped watching: report its exact message.
2. Run `triage`. When it exits nonzero, run it once more; a second failure
   unwatches and reports the exact message. Then follow its verdict:
   - `quiet`: one line for this PR, with no further reads; the watch stays on.
   - `stop`: run `state`, unwatch, and report the reasons and anything `state`
     shows that needs the user.
   - `act`: run one tick within the user's limits, rereading the skill first if
     it is no longer in context.
3. When a tick that ran a review ends waiting, run `triage` once more and follow
   its verdict: the watch never wakes on a base change made during the review.
