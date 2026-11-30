#!/usr/bin/env python3
"""Track one GitHub PR the reviewer reviewed with pr-review: which head has a report, and whether a wake needs one."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

PR_QUERY = """query($owner:String!,$repo:String!,$number:Int!){repository(owner:$owner,name:$repo){pullRequest(number:$number){
  state headRefOid baseRefName author{login}}}}"""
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
    return {"state": pr["state"], "head": pr["headRefOid"], "base_ref": pr["baseRefName"], "author": author,
            "pending_review": any(r.get("state") == "PENDING" for r in mine),
            "approved_head": any(r.get("state") == "APPROVED" and r.get("commit_id") == pr["headRefOid"] for r in mine)}


def summarize(pr: dict, data: dict) -> dict:
    reviewed = data.get("reviewed") or {}
    current = reviewed.get("head") == pr["head"] and reviewed.get("base_ref") == pr["base_ref"]
    reviewing = data.get("reviewing") or {}
    started = datetime.fromisoformat(reviewing["started_at"]) if reviewing else None
    return {"current": current, "complete": current and reviewed.get("complete") is True,
            "standing": reviewed.get("standing") if current else None,
            "questions": reviewed.get("questions") if current else None,
            "in_progress": reviewing.get("head") == pr["head"] and reviewing.get("base_ref") == pr["base_ref"]
            and started is not None and datetime.now(timezone.utc) - started < REVIEW_IN_PROGRESS}


def state(url: str, actor: str, state_file: Path, api=None) -> dict:
    target = parse_pr(url)
    data = load_state(state_file, target, actor)
    pr = read_pr(target, actor, api or GitHub(target["host"]))
    view = summarize(pr, data)
    return {"pr": target["url"], "author": pr["author"], "state": pr["state"], "head": pr["head"],
            "base_ref": pr["base_ref"], "reviewed": data.get("reviewed"), "review_current": view["current"],
            "review_complete": view["complete"], "standing_required": view["standing"],
            "open_questions": view["questions"], "review_in_progress": view["in_progress"],
            "pending_review": pr["pending_review"], "approved_head": pr["approved_head"],
            "done": pr["approved_head"],
            "clean_unapproved": view["complete"] and view["standing"] == 0 and view["questions"] == 0
            and not pr["approved_head"], "reports": data.get("reports", [])}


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
    if view["current"] or view["in_progress"]:
        return verdict("quiet", None)
    # A pending review blocks only the approval, so the new head still gets its report.
    return verdict("act", "the current head or base has no report and none is in progress")


@serialized
def begin(url: str, actor: str, state_file: Path, head: str, api=None) -> dict:
    """Mark a review of the current head and base as in progress."""
    target = parse_pr(url)
    data = load_state(state_file, target, actor)
    pr = read_pr(target, actor, api or GitHub(target["host"]))
    if pr["head"] != head:
        raise FollowupError("the PR head moved; read the state again before reviewing")
    data["reviewing"] = {"head": head, "base_ref": pr["base_ref"], "started_at": datetime.now(timezone.utc).isoformat()}
    save(state_file, data)
    return data


@serialized
def record(url: str, actor: str, state_file: Path, snapshot: Path, complete: bool, standing: int,
           questions: int, report: Path) -> dict:
    target = parse_pr(url)
    data = load_state(state_file, target, actor)
    frozen = json.loads(snapshot.read_text())["target"]
    if parse_pr(frozen["url"])["url"] != target["url"]:
        raise FollowupError("the review snapshot belongs to another PR")
    for name, value in (("standing", standing), ("questions", questions)):
        if type(value) is not int or value < 0:
            raise FollowupError(f"{name} must be a non-negative count")
    if not report.is_file():
        raise FollowupError(f"no report at {report}; record the review only after its report rendered")
    reviewing = data.get("reviewing") or {}
    # A newer review's marker survives an older run that finishes late.
    if reviewing.get("head") == frozen["head"] and reviewing.get("base_ref") == frozen["base_name"]:
        data.pop("reviewing")
    data["reviewed"] = {"head": frozen["head"], "base_ref": frozen["base_name"], "complete": complete,
                        "standing": standing, "questions": questions, "report": str(report),
                        "snapshot_sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest()}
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
    mark.add_argument("--standing", required=True, type=int)
    mark.add_argument("--questions", required=True, type=int)
    mark.add_argument("--report", required=True, type=Path)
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
                            args.standing, args.questions, args.report.resolve())
        print(json.dumps(output, indent=2))
        return 0
    except (FollowupError, OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print(f"pr-review-followup stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
