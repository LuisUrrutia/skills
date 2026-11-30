#!/usr/bin/env python3
"""Track one GitHub PR the reviewer reviewed with pr-review: which comparison has a report, and whether a wake needs one."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

PR_QUERY = """query($owner:String!,$repo:String!,$number:Int!){repository(owner:$owner,name:$repo){pullRequest(number:$number){
  state headRefOid baseRefName baseRefOid author{login}}}}"""
REVIEW_IN_PROGRESS = timedelta(hours=3)


class FollowupError(RuntimeError):
    pass


def serialized(operation):
    @wraps(operation)
    def guarded(url: str, actor: str, state_file: Path, *args, **kwargs):
        state_file = state_file.resolve()
        with state_file.with_name(state_file.name + ".lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise FollowupError("another follow-up operation owns this state file; retry after it finishes") from error
            return operation(url, actor, state_file, *args, **kwargs)
    return guarded


class GitHub:
    def __init__(self, host: str):
        self.host = host

    def call(self, endpoint: str, payload: dict | None = None):
        paginate = "per_page=100" in endpoint
        command = ["gh", "api", "--hostname", self.host, endpoint]
        if payload is not None:
            command += ["--input", "-"]
        if paginate:
            command += ["--paginate", "--slurp"]
        result = subprocess.run(command, input=json.dumps(payload) if payload is not None else "",
                                capture_output=True, text=True, timeout=120,
                                env={**os.environ, "GH_PROMPT_DISABLED": "1"})
        if result.returncode:
            raise FollowupError(f"GitHub request failed: {result.stderr.strip()}")
        value = json.loads(result.stdout)
        if isinstance(value, dict) and value.get("errors"):
            raise FollowupError(f"GraphQL errors: {value['errors']}")
        return [item for page in value for item in page] if paginate else value


def parse_pr(url: str) -> dict:
    match = re.fullmatch(r"https://([^/]+)/([^/]+)/([^/]+)/pull/(\d+)/?", url)
    if not match:
        raise FollowupError(f"not a pull request URL: {url}")
    host, owner, repo, number = match.groups()
    return {"url": f"https://{host}/{owner}/{repo}/pull/{number}", "host": host, "owner": owner,
            "repo": repo, "number": int(number), "prefix": f"repos/{owner}/{repo}/pulls/{number}"}


def save(path: Path, data: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    temporary.replace(path)


def load_state(state_file: Path, target: dict, actor: str) -> dict:
    data = json.loads(state_file.read_text()) if state_file.exists() else {"pr": target["url"], "actor": actor}
    if data.get("pr") != target["url"] or data.get("actor") != actor:
        raise FollowupError(f"state file belongs to {data.get('pr')} as {data.get('actor')}")
    return data


def read_pr(target: dict, actor: str, api) -> dict:
    # The reviewer's pending review is visible only to the reviewer.
    if (login := api.call("user").get("login")) != actor:
        raise FollowupError(f"GitHub actor differs from the reviewer: gh authenticates as {login!r}; "
                            "bind the reviewer's token to the command")
    pr = api.call("graphql", {"query": PR_QUERY, "variables": {
        "owner": target["owner"], "repo": target["repo"], "number": target["number"]}})["data"]["repository"]["pullRequest"]
    author = (pr["author"] or {}).get("login")
    if author == actor:
        raise FollowupError("the reviewer authored this PR; follow it with pr-followup instead")
    mine = [r for r in api.call(target["prefix"] + "/reviews?per_page=100")
            if (r.get("user") or {}).get("login") == actor]
    # A moved base tip can change the merge-base, and with it the diff, while head and base branch stay the same.
    compare = api.call(f"repos/{target['owner']}/{target['repo']}/compare/{pr['baseRefOid']}...{pr['headRefOid']}")
    merge_base = (compare.get("merge_base_commit") or {}).get("sha")
    if not merge_base:
        raise FollowupError("GitHub returned no merge-base for the PR's base and head")
    return {"state": pr["state"], "head": pr["headRefOid"], "base_ref": pr["baseRefName"], "merge_base": merge_base,
            "author": author,
            "pending_review": any(r.get("state") == "PENDING" for r in mine),
            "approved_head": any(r.get("state") == "APPROVED" and r.get("commit_id") == pr["headRefOid"] for r in mine)}


def comparison(head: str, base_ref: str, merge_base: str) -> str:
    return f"{head}@{base_ref}@{merge_base}"


def summarize(pr: dict, data: dict) -> dict:
    # Reviews are keyed by comparison, so a late run never replaces a newer one, and state from the
    # comment-era helper, which kept no report, never counts as a review.
    key = comparison(pr["head"], pr["base_ref"], pr["merge_base"])
    review = (data.get("reviews") or {}).get(key)
    reviewing = data.get("reviewing") or {}
    started = datetime.fromisoformat(reviewing["started_at"]) if reviewing.get("started_at") else None
    return {"review": review,
            "in_progress": reviewing.get("comparison") == key
            and started is not None and datetime.now(timezone.utc) - started < REVIEW_IN_PROGRESS}


def state(url: str, actor: str, state_file: Path, api=None) -> dict:
    target = parse_pr(url)
    data = load_state(state_file, target, actor)
    pr = read_pr(target, actor, api or GitHub(target["host"]))
    view = summarize(pr, data)
    review = view["review"]
    return {"pr": target["url"], "author": pr["author"], "state": pr["state"], "head": pr["head"],
            "base_ref": pr["base_ref"], "merge_base": pr["merge_base"], "review": review,
            "review_current": review is not None, "review_in_progress": view["in_progress"],
            "pending_review": pr["pending_review"], "approved_head": pr["approved_head"],
            "done": pr["approved_head"],
            "clean_unapproved": review is not None and review.get("outcome") == "not-approved" and review["clean"]
            and not pr["approved_head"],
            "approval_uncertain": review is not None and review.get("outcome") == "approval-pending"
            and not pr["approved_head"],
            "reports": data.get("reports", [])}


def triage(url: str, actor: str, state_file: Path, api=None) -> dict:
    """Route a wake without judgment: only what no tick has judged acts. Writes nothing."""
    target = parse_pr(url)
    data = load_state(state_file, target, actor)
    pr = read_pr(target, actor, api or GitHub(target["host"]))
    view = summarize(pr, data)

    def verdict(name: str, reason: str | None) -> dict:
        return {"verdict": name, "reasons": [reason] if reason else [], "head": pr["head"]}

    if pr["state"] != "OPEN":
        return verdict("stop", f"the PR is {pr['state'].lower()}")
    if pr["approved_head"]:
        return verdict("stop", "the reviewer approved this head")
    if view["review"] or view["in_progress"]:
        return verdict("quiet", None)
    # A pending review blocks only the approval, so the new head still gets its report.
    return verdict("act", "the current head, base branch and merge-base have no report and none is in progress")


@serialized
def begin(url: str, actor: str, state_file: Path, head: str, api=None) -> dict:
    """Mark a review of the current comparison as in progress."""
    target = parse_pr(url)
    data = load_state(state_file, target, actor)
    pr = read_pr(target, actor, api or GitHub(target["host"]))
    if pr["head"] != head:
        raise FollowupError("the PR head moved; read the state again before reviewing")
    data["reviewing"] = {"comparison": comparison(head, pr["base_ref"], pr["merge_base"]), "run": uuid.uuid4().hex,
                         "started_at": datetime.now(timezone.utc).isoformat()}
    save(state_file, data)
    return data


OUTCOMES = ("approved", "approval-pending", "not-approved", "incomplete")


@serialized
def record(url: str, actor: str, state_file: Path, snapshot: Path, complete: bool, clean: bool, standing: int,
           questions: int, report: Path, run: str | None = None, outcome: str = "not-approved") -> dict:
    target = parse_pr(url)
    data = load_state(state_file, target, actor)
    manifest = json.loads(snapshot.read_text())
    frozen = manifest["target"]
    if parse_pr(frozen["url"])["url"] != target["url"]:
        raise FollowupError("the review snapshot belongs to another PR")
    for name, value in (("standing", standing), ("questions", questions)):
        if type(value) is not int or value < 0:
            raise FollowupError(f"{name} must be a non-negative count")
    if clean and not (complete and standing == 0 and questions == 0):
        raise FollowupError("a clean review must be complete with no standing required finding or open question")
    if outcome not in OUTCOMES:
        raise FollowupError(f"outcome must be one of {list(OUTCOMES)}")
    if outcome in ("approved", "approval-pending") and not clean or outcome == "incomplete" and complete:
        raise FollowupError(f"a {'clean' if clean else 'complete' if complete else 'incomplete'} review cannot end {outcome}")
    if not report.is_file():
        raise FollowupError(f"no report at {report}; record the review only after its report rendered")
    key = comparison(frozen["head"], frozen["base_name"], manifest["merge_base"])
    # A run clears its own marker even when the PR moved before its snapshot; a newer run's marker survives.
    reviewing = data.get("reviewing") or {}
    if (reviewing.get("run") == run) if run else reviewing.get("comparison") == key:
        data.pop("reviewing", None)
    data.setdefault("reviews", {})[key] = {
        "head": frozen["head"], "base_ref": frozen["base_name"], "merge_base": manifest["merge_base"],
        "complete": complete, "clean": clean, "outcome": outcome, "standing": standing, "questions": questions,
        "report": str(report),
        "snapshot_sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest(),
        "recorded_at": datetime.now(timezone.utc).isoformat()}
    if str(report) not in (reports := data.setdefault("reports", [])):
        reports.append(str(report))
    save(state_file, data)
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    read = commands.add_parser("state", help="report the PR, the recorded review and its reports")
    route = commands.add_parser("triage", help="decide whether a wake needs a tick; writes nothing")
    start = commands.add_parser("begin", help="mark a review of the current head as in progress")
    mark = commands.add_parser("record", help="record the review and report a pr-review run produced")
    for command in (read, route, start, mark):
        command.add_argument("--pr", required=True)
        command.add_argument("--actor", required=True)
        command.add_argument("--state-file", required=True, type=Path)
    start.add_argument("--head", required=True)
    mark.add_argument("--snapshot", required=True, type=Path)
    mark.add_argument("--complete", choices=("true", "false"), required=True)
    mark.add_argument("--clean", choices=("true", "false"), required=True)
    mark.add_argument("--standing", required=True, type=int)
    mark.add_argument("--questions", required=True, type=int)
    mark.add_argument("--report", required=True, type=Path)
    mark.add_argument("--run", help="the run ID begin returned for this review")
    mark.add_argument("--outcome", required=True, choices=OUTCOMES, help="the report's final outcome status")
    args = parser.parse_args()
    state_file = args.state_file.resolve()
    try:
        if args.command == "state":
            output = state(args.pr, args.actor, state_file)
        elif args.command == "triage":
            output = triage(args.pr, args.actor, state_file)
        elif args.command == "begin":
            output = begin(args.pr, args.actor, state_file, args.head)
        else:
            output = record(args.pr, args.actor, state_file, args.snapshot.resolve(), args.complete == "true",
                            args.clean == "true", args.standing, args.questions, args.report.resolve(), args.run, args.outcome)
        print(json.dumps(output, indent=2))
        return 0
    except (FollowupError, OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print(f"pr-review-followup stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
