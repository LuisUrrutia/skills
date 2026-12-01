#!/usr/bin/env python3
"""Approve the frozen PR head on GitHub as the intended actor when report.json shows a clean review; pr-review's only write."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from render_report import ReportError, approval_blockers, validate
from snapshot import SnapshotError, verify


class ApproveError(RuntimeError):
    pass


class RejectedError(ApproveError):
    """GitHub definitely refused the request (HTTP 4xx); nothing was written."""


class GitHub:
    def __init__(self, host: str):
        # gh reads GH_TOKEN only for github.com and *.ghe.com; Enterprise Server hosts read GH_ENTERPRISE_TOKEN.
        variable = "GH_TOKEN" if host == "github.com" or host.endswith(".ghe.com") else "GH_ENTERPRISE_TOKEN"
        if not os.environ.get(variable):
            raise ApproveError(f"no {variable} for {host}: bind the intended actor's token for this command "
                               "instead of using or switching the active gh account")
        self.host = host

    def call(self, endpoint: str, payload: dict | None = None, paginate: bool = False):
        command = ["gh", "api", "--hostname", self.host, endpoint]
        if payload is not None:
            command += ["--input", "-"]
        if paginate:
            command += ["--paginate", "--slurp"]
        result = subprocess.run(command, input=json.dumps(payload) if payload is not None else "",
                                capture_output=True, text=True, timeout=120,
                                env={**os.environ, "GH_PROMPT_DISABLED": "1"})
        if result.returncode:
            if re.search(r"HTTP 4\d\d", result.stderr):
                raise RejectedError(f"GitHub rejected the request: {result.stderr.strip()}")
            raise ApproveError(f"GitHub request failed: {result.stderr.strip()}")
        value = json.loads(result.stdout)
        if isinstance(value, dict) and value.get("errors"):
            raise ApproveError(f"GraphQL errors: {value['errors']}")
        if paginate:
            if not isinstance(value, list) or any(not isinstance(page, list) for page in value):
                raise ApproveError("expected paginated review arrays")
            return [item for page in value for item in page]
        return value


OWN_THREADS = """query($owner:String!,$repo:String!,$number:Int!){repository(owner:$owner,name:$repo){pullRequest(number:$number){
  reviewThreads(first:100){pageInfo{hasNextPage} nodes{id isResolved comments(first:1){nodes{author{login}}}}}}}}"""


def save(path: Path, state: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2) + "\n")
    temporary.replace(path)


UNCERTAIN = (ApproveError, subprocess.TimeoutExpired, json.JSONDecodeError)


def author_login(review: dict) -> str | None:
    # GitHub returns a null user for a review whose account was deleted.
    return (review.get("user") or {}).get("login")


def current_approval(reviews: list[dict], actor: str, head: str) -> dict | None:
    """The actor's approval of head when it is their latest formal review; GitHub keeps a superseded one APPROVED."""
    formal = [r for r in reviews if author_login(r) == actor and r.get("state") in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")]
    latest = formal[-1] if formal else None
    return latest if latest and latest["state"] == "APPROVED" and latest.get("commit_id") == head else None


def check_report(report: dict, manifest: dict, changed_paths: list[str]) -> None:
    """The report must describe this frozen review, cover every frozen changed path and show it clean before anything is written."""
    validate(report)
    target, pr = manifest["target"], report["pr"]
    if (pr["url"].rstrip("/") != target["url"].rstrip("/") or pr["head_sha"] != target["head"]
            or pr["base_ref"] != target["base_name"] or pr["merge_base_sha"] != manifest["merge_base"]):
        raise ApproveError("report.json describes another PR, head, base branch or merge-base than the snapshot")
    covered = sorted(entry["path"] for entry in report["coverage"])
    if covered != sorted(changed_paths):
        missing, extra = sorted(set(changed_paths) - set(covered)), sorted(set(covered) - set(changed_paths))
        raise ApproveError(f"report.json coverage does not match the frozen changed paths: missing {missing}, extra {extra}")
    if blockers := approval_blockers(report):
        raise ApproveError(f"the review is not clean: {'; '.join(blockers)}")


def approve(snapshot: Path, actor: str, receipt: Path, report: Path, nonblocking_threads: list[str],
            api=None) -> dict:
    receipt = receipt.resolve()
    with receipt.with_name(receipt.name + ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ApproveError("another approval run owns this receipt; let it finish") from error
        return _approve(snapshot, actor, receipt, report, nonblocking_threads, api)


def _approve(snapshot: Path, actor: str, receipt: Path, report: Path, nonblocking_threads: list[str], api) -> dict:
    manifest = verify(snapshot)
    target = manifest["target"]
    # verify() hashed changed-paths.json with the other frozen inputs.
    check_report(json.loads(report.read_text()), manifest, json.loads((snapshot.parent / "changed-paths.json").read_text()))
    api = api or GitHub(target["host"])
    prefix = f"repos/{target['repository']}/pulls/{target['number']}"
    identity = {"target": target, "actor": actor}
    state = json.loads(receipt.read_text()) if receipt.exists() else {"identity": identity}
    if state.get("identity") != identity:
        raise ApproveError("receipt belongs to a different actor, target or head")
    if state.get("pending_operation"):
        raise ApproveError("previous approval outcome is uncertain; read back the actor's reviews before retrying")
    if state.get("status") == "APPROVED":
        return state

    login = api.call("user").get("login")
    if login != actor:
        raise ApproveError(f"gh authenticates as {login!r}, not the intended actor {actor!r}; "
                           "bind the actor's token instead of switching the active gh account")

    def drift() -> str | None:
        """Why the live PR no longer matches the reviewed comparison, or None."""
        # Strict indexing: a malformed response raises instead of reading as a drift.
        current = api.call(prefix)
        if current["user"]["login"] == actor:
            raise ApproveError("the actor authored this PR; follow it with pr-followup instead")
        if current["state"] != "open":
            return f"the PR is {current['state']}"
        if current["base"]["ref"] != target["base_name"]:
            return "the PR base branch changed"
        if current["head"]["sha"] != target["head"]:
            return "the PR head moved"
        base = current["base"]["sha"]
        if base != target["base"]:
            compare = api.call(f"repos/{target['repository']}/compare/{base}...{target['head']}")
            if compare["merge_base_commit"]["sha"] != manifest["merge_base"]:
                return "the PR merge-base changed"
        return None

    def preflight() -> None:
        verify(snapshot)
        if reason := drift():
            raise ApproveError(f"{reason} since the snapshot; review again before approving")
        reviews = [r for r in api.call(prefix + "/reviews?per_page=100", paginate=True)
                   if author_login(r) == actor]
        if any(r.get("state") == "PENDING" for r in reviews):
            raise ApproveError("the actor has an unsubmitted review; it belongs to the user, so approving would submit it")
        owner, name = target["repository"].split("/")
        threads = api.call("graphql", {"query": OWN_THREADS, "variables": {
            "owner": owner, "repo": name, "number": target["number"]}})["data"]["repository"]["pullRequest"]["reviewThreads"]
        if threads["pageInfo"]["hasNextPage"]:
            raise ApproveError("the PR has more than 100 review threads; refusing to approve on a partial view")
        blocking = [node["id"] for node in threads["nodes"]
                    if not node["isResolved"] and node["id"] not in nonblocking_threads and node["comments"]["nodes"]
                    and (node["comments"]["nodes"][0]["author"] or {}).get("login") == actor]
        if blocking:
            raise ApproveError(f"the actor's unresolved threads {blocking} still hold a required point; "
                               "the user decides whether to resolve them")
        return reviews

    def existing_approval():
        return current_approval(api.call(prefix + "/reviews?per_page=100", paginate=True), actor, target["head"])

    review = current_approval(preflight(), actor, target["head"])
    if review is None:
        # The paginated reads above take time; GitHub's write binds only the head, so recheck the comparison last.
        if reason := drift():
            raise ApproveError(f"{reason} during the preflight; review again before approving")
        state["pending_operation"] = "approve"
        save(receipt, state)
        created, failure = None, None
        try:
            created = api.call(prefix + "/reviews", {"commit_id": target["head"], "event": "APPROVE"})
        except RejectedError:
            state.pop("pending_operation", None)
            save(receipt, state)
            raise
        except UNCERTAIN as error:
            failure = error
        # A lost or unreadable response is settled by the actor's reviews; the marker stays only when no read works.
        try:
            review = (api.call(prefix + f"/reviews/{created['id']}")
                      if isinstance(created, dict) and created.get("id") else existing_approval())
        except UNCERTAIN:
            try:
                review = existing_approval()
            except UNCERTAIN as error:
                raise ApproveError("approval outcome is uncertain and the actor's reviews are unreadable; "
                                   "pending_operation stays set") from error
        if review is None:
            # A timed-out write can still land after the read, so only a definite rejection clears the marker.
            raise ApproveError(f"approval outcome is uncertain ({failure or 'GitHub returned no review ID'}) and no "
                               "approval is visible yet; pending_operation stays set")
        if (review.get("state") != "APPROVED" or review.get("commit_id") != target["head"]
                or author_login(review) != actor or (review.get("body") or "")):
            raise ApproveError("approval did not read back as the actor's bodiless APPROVED review at the frozen head")
    state.pop("pending_operation", None)
    state.update(status="APPROVED", review_id=review["id"], approved_at=datetime.now(timezone.utc).isoformat())
    save(receipt, state)
    try:
        if reason := drift():
            state["moved_after_approval"] = reason
    except Exception as error:  # the approval is confirmed; a bad status read must not turn it into a failure
        state["moved_after_approval"] = f"unknown: the PR could not be read after approving ({error})"
    save(receipt, state)
    return state


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("snapshot", "receipt"):
        parser.add_argument("--" + flag, required=True, type=Path)
    parser.add_argument("--actor", required=True)
    parser.add_argument("--report", required=True, type=Path, help="the report.json that shows the review clean")
    parser.add_argument("--nonblocking-thread", action="append", default=[],
                        help="an unresolved thread of the actor that holds no standing required point; repeatable")
    args = parser.parse_args()
    try:
        state = approve(args.snapshot.resolve(), args.actor, args.receipt, args.report.resolve(),
                        args.nonblocking_thread)
        print(json.dumps({key: state[key] for key in ("status", "review_id", "moved_after_approval") if key in state}))
        return 0
    except (ApproveError, ReportError, SnapshotError, OSError, ValueError, KeyError, TypeError,
            subprocess.TimeoutExpired) as error:
        print(f"approval stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
