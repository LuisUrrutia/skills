# HTML report

Read before writing the business context and before writing `report.json`.
`scripts/render_report.py` validates the data and owns the page layout: the
business context first, then the outcome and a summary by class and severity,
findings grouped by class, open questions and the review basis.

## Business context

Explain why the business or product needs this change, not how the code does it.
Answer, as far as sources allow: the problem or opportunity, who it affects
(customers, merchants, partners, internal teams), the expected outcome or value,
how it fits the larger initiative or roadmap, and what is out of scope.

Read the subject ticket, its parent epic or initiative, and the product documents
they link (specifications, Confluence or Aha pages, decision records) through the
profile's Tracker access or the tools the host connects; then the PR title and
body, closing issues and linked discussions. Code, commits and branch names
support only inferred points. Each point is `stated`, citing the sources that
say it, or `inferred`, with its reasoning in the text. Record an unreadable or
absent source in `gaps`. When no source supports a purpose, leave `points`
empty, say so in the summary and explain it in `gaps`, rather than presenting a
guess as the reason.

## report.json

```json
{
  "pr": {"url", "number", "title", "author", "repository", "base_ref", "merge_base_sha", "head_ref", "head_sha"},
  "generated_at": "ISO 8601 time",
  "outcome": {"status": "approval-pending | approved | not-approved | incomplete", "summary": "one sentence"},
  "business_context": {
    "summary": "two or three sentences",
    "points": [{"topic": "Problem", "text": "...", "basis": "stated | inferred", "sources": ["S1"]}],
    "sources": [{"id": "S1", "label": "ABC-123 Ticket title", "url": "optional http(s) URL"}],
    "gaps": ["..."]
  },
  "findings": [{
    "id": "C1", "title": "...", "class": "auditor Class", "severity": "blocker | high | med | low",
    "action": "required | optional", "status": "new | already-raised | accepted-deferral",
    "locations": [{"path": "src/file.ts", "line": 48, "side": "RIGHT | LEFT"}],
    "affected": "...", "impact": "...", "recommendation": "...",
    "evidence": [{"role": "producer", "location": "src/file.ts:48", "claim": "..."}],
    "feedback": "who raised it where, or the deferral's ticket or decision link"
  }],
  "questions": [{"id": "Q1", "location": "...", "question": "...", "needed_evidence": "..."}],
  "checks": [{"result": "pass | fail | not-run", "command": "...", "outcome": "..."}],
  "coverage": [{"path": "src/file.ts", "status": "reviewed | partial | unreadable", "note": "why, unless reviewed"}],
  "feedback_complete": true,
  "engines": [{"name": "Codex | Claude", "status": "succeeded | failed", "detail": "model, effort, elapsed time or failure"}]
}
```

Take findings, questions, checks and coverage from the validated `review.md`
and the ledger, one entry per verified root cause with every verified site in
`locations` and at least one evidence entry; `side` defaults to `RIGHT`, and a
finding without a line, such as the PR title, has no `line` or no locations.
`coverage` carries one entry per path of the frozen `changed-paths.json`, with
the status `review.md` records. `feedback` is required unless the status is
`new`. `feedback_complete` is false
when any feedback channel stayed unreadable after recovery. Text fields render
`code` spans and escape everything else.

The script refuses an `approved` or `approval-pending` outcome unless both engines succeeded,
feedback is complete, every `coverage` entry is `reviewed`, no required finding
stands outside accepted deferrals and no question is open; it refuses
`incomplete` unless an engine failed or feedback is incomplete. `approve.py`
applies the same check before it writes and also refuses unless `coverage`
lists exactly the frozen changed paths.

## Render and deliver

```bash
python3 "$SKILL_DIR/scripts/render_report.py" --input "$SCRATCHPAD/report.json" \
  --output "$REPORT_DIR/<host>-<owner>-<repo>-pr-<number>-<head12>-<base8>-<merge-base12>.html"
```

`$REPORT_DIR` is the directory the user or the follow-up names, otherwise
`$HOME/Reviews`; `<base8>` is the first 8 hex digits of the SHA-256 of the base
branch name (`printf %s "$BASE_REF" | shasum -a 256 | cut -c1-8`), so branch
names that differ only in punctuation keep separate files. Each comparison of head, base branch and
merge-base keeps its own file, readable only by its owner; a rerun of the same
comparison replaces its file. The page is self-contained and opens offline. A
nonzero exit names the field to fix; no report exists until it exits 0. Keep
the report local: publishing it anywhere else needs the user's request.
