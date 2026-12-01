# Triage thread

Read in T3 Code before arming the watch, and on each wake of a triage thread.
Most wakes change nothing a tick must judge, so by the user's standing decision
each follow-up waits in its own thread on a cheap model. That thread owns the
watch, routes each wake with the helper's `triage` command, and hands every tick
that needs judgment to the model that started the follow-up.

## Start it

When a tick ends waiting, no watch is on, and this thread is neither a triage
thread nor a delegated child:

1. Look for a thread titled `Review follow-up as <reviewer>: <PR URL>` with
   `t3_thread_list` or `t3_thread_search`. When a live one exists, it owns this
   follow-up: report its link, and answer here only status questions.
2. Read this thread's model selection with `t3_thread_configure`; it becomes the
   acting model, passed to `delegate_task` as `target` with its `instanceId` as
   `providerInstanceId`, and its model and options unchanged.
3. Choose the triage model from `orchestrator_capabilities`: search `luna` and
   take the newest `luna` model of an enabled Codex provider, the newest being
   the highest version in its ID. Otherwise search `haiku` and take the newest
   Claude Haiku. Set its `medium` effort. When neither is offered, arm the
   watch here as [cadence.md](cadence.md) says.
4. Run `t3_thread_launch` with that `modelSelection`, this thread's workspace
   (`existing_worktree` with its path when this thread runs in a worktree,
   otherwise `root`), that title, and a message that names the PR URL, the
   reviewer, every limit the user set on this follow-up (such as no approval),
   the absolute state file path, the full helper command form under the
   reviewer's binding, this file's absolute path, the acting model, and: "Follow
   Route a wake. Do not load the whole skill."
5. Wait with `t3_thread_wait` until that first run ends, waiting again after a
   timeout, then list its pull requests with `list_thread_pull_requests`. When
   this PR shows `watching: true`, report the link: that thread now owns the
   watch and every later tick. Otherwise report the link, that run's result,
   and that nothing watches the PR, and arm nothing: that thread may already
   hold a stop from the user, and no T3 call hands the watch back atomically.
   Send that thread no message to make it arm: it is a top-level thread, so
   the user sees your message there as an incoming one. When that run's triage
   verdict was `quiet`, T3 did not refuse its watch call, and a fresh read shows
   the PR still open, tell the user instead that asking that thread to watch the
   PR retries the watch. Arm the watch here, and report why, only when the
   launch failed before it created a thread.

## Route a wake

The launch message is not a user message: the first turn starts at step 4.
Whenever no watch is on, as in the first turn or after the user answers a
handback, the turn's last call is `watch_pull_request` for this PR whatever the
verdict, unless the route ended the follow-up.

1. A message from the user that only asks for status: answer from `state` and
   leave any child and the watch alone. Any other message: cancel a running
   child with `task_cancel`, since a cancelled child never wakes you. Then
   unwatch and report for a stop; otherwise delegate the message now as below,
   with the user's words, and carry any new limit into every later task.
2. A wake saying T3 stopped watching: report its exact message and end the turn.
3. While this thread's tick child is running, reply in one line and end the
   turn; its completion wakes you.
4. Run `triage`. When it exits nonzero, run it once more; a second failure
   unwatches and reports the exact message. Then follow its verdict:
   - `quiet`: reply in one line and end the turn, calling `watch_pull_request`
     last when no watch is on. A quiet verdict never delegates.
   - `stop` or `report`: run `state`, unwatch, and report the reasons and
     anything `state` shows that needs the user.
   - `act`: delegate one tick.
5. Delegate with `delegate_task`: `mode: async`, `role: review`, `isolation:
   shared`, the acting model as `target`, and a task naming the PR URL, the
   reviewer, the user's limits, the state file, the full helper command form,
   the triage reasons, and: "Run one `pr-review-followup` tick from Run one tick
   within those limits. You may use `pr-review`'s T3 child-task transport. Leave
   the watch to the parent. Return the tick report, the `record` result when it
   recorded one, and whether the follow-up ends waiting or for the user; end with
   `PR <URL>, head <SHA>, checks and reviews <state>`."
6. On its completion, relay the tick report. When it ends for the user or failed,
   unwatch first and report. Otherwise run
   `triage` once more and follow its verdict, which covers events that arrived
   during the tick.

After delegating, end the turn at once, arming the watch first when none is
on. The child's completion wakes you, so never wait on it with
`t3_thread_wait` or `task_status`, and never delegate again while it runs: a
cheap model that waited and then re-delegated started a second acting turn on
the same PR.

A T3 tool can load late or under another namespace, such as
`t3-code-direct.delegate_task`: search for it and call it once before reporting
it absent, and quote the exact error when the call fails.

This thread only routes: it never runs `begin`, `record` or `pr-review`.
