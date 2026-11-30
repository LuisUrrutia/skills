#!/usr/bin/env python3
"""Validate report.json and render it as one self-contained HTML review report."""
from __future__ import annotations

import argparse
import html
import json
import re
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

CLASSES = ("correctness", "security", "requirements", "standards", "maintainability", "performance", "verification")
SEVERITIES = ("blocker", "high", "med", "low")
ACTIONS = ("required", "optional")
STATUSES = ("new", "already-raised", "accepted-deferral")
BASES = ("stated", "inferred")
OUTCOMES = {"approved": "Approved", "approval-pending": "Clean, approval pending", "not-approved": "Not approved",
            "incomplete": "Incomplete review"}
COVERAGE = ("reviewed", "partial", "unreadable")
ROSTER = {"Codex", "Claude"}
CSS = Path(__file__).resolve().parent.parent / "assets" / "report.css"


class ReportError(ValueError):
    pass


def text(value, where: str, optional: bool = False) -> str:
    if optional and value is None:
        return ""
    if not isinstance(value, str) or not value.strip():
        raise ReportError(f"{where} must be a non-empty string")
    return value


def items(value, where: str) -> list:
    if not isinstance(value, list):
        raise ReportError(f"{where} must be an array")
    return value


def fields(value, where: str, required: set, allowed: set = frozenset()) -> dict:
    if not isinstance(value, dict):
        raise ReportError(f"{where} must be an object")
    if missing := required - set(value):
        raise ReportError(f"{where} lacks {sorted(missing)}")
    if extra := set(value) - required - allowed:
        raise ReportError(f"{where} has unknown fields {sorted(extra)}")
    return value


def one_of(value, choices, where: str) -> str:
    if value not in choices:
        raise ReportError(f"{where} must be one of {list(choices)}")
    return value


def validate(report: dict) -> dict:
    fields(report, "report", {"pr", "generated_at", "outcome", "business_context", "findings", "questions",
                              "checks", "coverage", "engines", "feedback_complete"})
    pr = fields(report["pr"], "pr", {"url", "number", "title", "author", "repository", "base_ref", "merge_base_sha",
                                     "head_ref", "head_sha"})
    match = re.fullmatch(r"https://[^/]+/[^/]+/[^/]+/pull/(\d+)", str(pr["url"]))
    if not match or type(pr["number"]) is not int or int(match[1]) != pr["number"]:
        raise ReportError("pr.url must be a pull request URL whose number is pr.number")
    if type(report["feedback_complete"]) is not bool:
        raise ReportError("feedback_complete must be a boolean")
    for key in ("title", "author", "repository", "base_ref", "merge_base_sha", "head_ref", "head_sha"):
        text(pr[key], f"pr.{key}")
    text(report["generated_at"], "generated_at")
    outcome = fields(report["outcome"], "outcome", {"status", "summary"})
    one_of(outcome["status"], OUTCOMES, "outcome.status")
    text(outcome["summary"], "outcome.summary")

    context = fields(report["business_context"], "business_context", {"summary", "points", "sources", "gaps"})
    text(context["summary"], "business_context.summary")
    source_ids = set()
    for i, source in enumerate(items(context["sources"], "business_context.sources")):
        fields(source, f"business_context.sources[{i}]", {"id", "label"}, {"url"})
        if text(source["id"], f"business_context.sources[{i}].id") in source_ids:
            raise ReportError(f"business_context.sources[{i}].id repeats {source['id']}")
        source_ids.add(source["id"])
        text(source["label"], f"business_context.sources[{i}].label")
        if "url" in source and not re.match(r"https?://", text(source["url"], f"business_context.sources[{i}].url")):
            raise ReportError(f"business_context.sources[{i}].url must be an http or https URL")
    if not items(context["points"], "business_context.points") and not items(context["gaps"], "business_context.gaps"):
        raise ReportError("business_context needs a point, or gaps that explain why none is supported")
    for i, point in enumerate(context["points"]):
        where = f"business_context.points[{i}]"
        fields(point, where, {"topic", "text", "basis", "sources"})
        text(point["topic"], f"{where}.topic")
        text(point["text"], f"{where}.text")
        one_of(point["basis"], BASES, f"{where}.basis")
        cited = items(point["sources"], f"{where}.sources")
        if not all(isinstance(c, str) for c in cited):
            raise ReportError(f"{where}.sources must be source IDs")
        if unknown := set(cited) - source_ids:
            raise ReportError(f"{where} cites unknown sources {sorted(unknown)}")
        if point["basis"] == "stated" and not cited:
            raise ReportError(f"{where} is stated but cites no source")
    for i, gap in enumerate(items(context["gaps"], "business_context.gaps")):
        text(gap, f"business_context.gaps[{i}]")

    ids = set()
    for i, finding in enumerate(items(report["findings"], "findings")):
        where = f"findings[{i}]"
        fields(finding, where, {"id", "title", "class", "severity", "action", "status", "locations", "affected",
                                "impact", "evidence", "recommendation"}, {"feedback"})
        if finding["id"] in ids:
            raise ReportError(f"{where}.id repeats {finding['id']}")
        ids.add(text(finding["id"], f"{where}.id"))
        for key in ("title", "affected", "impact", "recommendation"):
            text(finding[key], f"{where}.{key}")
        one_of(finding["class"], CLASSES, f"{where}.class")
        one_of(finding["severity"], SEVERITIES, f"{where}.severity")
        one_of(finding["action"], ACTIONS, f"{where}.action")
        one_of(finding["status"], STATUSES, f"{where}.status")
        if finding["status"] != "new":
            text(finding.get("feedback"), f"{where}.feedback")
        else:
            text(finding.get("feedback"), f"{where}.feedback", optional=True)
        for j, location in enumerate(items(finding["locations"], f"{where}.locations")):
            fields(location, f"{where}.locations[{j}]", {"path"}, {"line", "side"})
            text(location["path"], f"{where}.locations[{j}].path")
            if "line" in location and (type(location["line"]) is not int or location["line"] < 1):
                raise ReportError(f"{where}.locations[{j}].line must be a positive integer")
            one_of(location.get("side", "RIGHT"), ("LEFT", "RIGHT"), f"{where}.locations[{j}].side")
        if not items(finding["evidence"], f"{where}.evidence"):
            raise ReportError(f"{where}.evidence needs at least one entry")
        for j, entry in enumerate(finding["evidence"]):
            fields(entry, f"{where}.evidence[{j}]", {"role", "location", "claim"})
            for key in ("role", "location", "claim"):
                text(entry[key], f"{where}.evidence[{j}].{key}")
    for i, question in enumerate(items(report["questions"], "questions")):
        fields(question, f"questions[{i}]", {"id", "location", "question", "needed_evidence"})
        for key in ("id", "location", "question", "needed_evidence"):
            text(question[key], f"questions[{i}].{key}")
    for i, check in enumerate(items(report["checks"], "checks")):
        fields(check, f"checks[{i}]", {"result", "command", "outcome"})
        one_of(check["result"], ("pass", "fail", "not-run"), f"checks[{i}].result")
        text(check["command"], f"checks[{i}].command")
        text(check["outcome"], f"checks[{i}].outcome")
    paths = set()
    for i, entry in enumerate(items(report["coverage"], "coverage")):
        where = f"coverage[{i}]"
        fields(entry, where, {"path", "status"}, {"note"})
        if text(entry["path"], f"{where}.path") in paths:
            raise ReportError(f"{where}.path repeats {entry['path']}")
        paths.add(entry["path"])
        if one_of(entry["status"], COVERAGE, f"{where}.status") != "reviewed":
            text(entry.get("note"), f"{where}.note")
        else:
            text(entry.get("note"), f"{where}.note", optional=True)
    for i, engine in enumerate(items(report["engines"], "engines")):
        fields(engine, f"engines[{i}]", {"name", "status", "detail"})
        text(engine["name"], f"engines[{i}].name")
        one_of(engine["status"], ("succeeded", "failed"), f"engines[{i}].status")
        text(engine["detail"], f"engines[{i}].detail")

    blockers = approval_blockers(report)
    if outcome["status"] in ("approved", "approval-pending") and blockers:
        raise ReportError(f"an {outcome['status']} outcome is not supported: {'; '.join(blockers)}")
    if outcome["status"] == "incomplete" and complete(report):
        raise ReportError("an incomplete outcome needs a failed engine or unread feedback")
    return report


def complete(report: dict) -> bool:
    engines = report["engines"]
    return ({e["name"] for e in engines} == ROSTER and len(engines) == len(ROSTER)
            and all(e["status"] == "succeeded" for e in engines) and report["feedback_complete"])


def approval_blockers(report: dict) -> list[str]:
    """Why a validated report is not clean; empty when the PR may be approved."""
    blockers = []
    if not complete(report):
        blockers.append("both Codex and Claude must succeed and existing feedback must be read completely")
    if any(f["action"] == "required" and f["status"] != "accepted-deferral" for f in report["findings"]):
        blockers.append("a required finding stands")
    if report["questions"]:
        blockers.append("a decisive question is open")
    if gaps(report):
        blockers.append("changed paths were not fully reviewed")
    return blockers


def gaps(report: dict) -> list[dict]:
    return [entry for entry in report["coverage"] if entry["status"] != "reviewed"]


def inline(value: str) -> str:
    """Escape text and render `code` spans."""
    parts = re.split(r"`([^`]+)`", value)
    return "".join(f"<code>{html.escape(part)}</code>" if i % 2 else html.escape(part) for i, part in enumerate(parts))


def location_link(pr: dict, location: dict) -> str:
    side = location.get("side", "RIGHT")
    sha = pr["head_sha"] if side == "RIGHT" else pr["merge_base_sha"]
    repository_url = pr["url"].rsplit("/pull/", 1)[0]
    anchor = f"#L{location['line']}" if "line" in location else ""
    path = location["path"]
    label = path + (f":{location['line']}" if "line" in location else "") + (" (base)" if side == "LEFT" else "")
    href = html.escape(f"{repository_url}/blob/{sha}/{quote(path)}{anchor}")
    return f'<a href="{href}"><code>{html.escape(label)}</code></a>'


def badge(kind: str, value: str, label: str | None = None) -> str:
    return f'<span class="badge {kind}-{html.escape(value)}">{html.escape(label or value)}</span>'


def render(report: dict, css: str) -> str:
    pr, context, findings = report["pr"], report["business_context"], report["findings"]
    sources = {s["id"]: s for s in context["sources"]}
    out = [f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PR #{pr['number']} review</title>
<style>{css}</style>
</head>
<body>
<header>
<p class="eyebrow">{html.escape(pr['repository'])} · PR <a href="{html.escape(pr['url'])}">#{pr['number']}</a> by {html.escape(pr['author'])}</p>
<h1>{inline(pr['title'])}</h1>
<p class="meta"><code>{html.escape(pr['head_ref'])}</code> → <code>{html.escape(pr['base_ref'])}</code> at <code>{html.escape(pr['head_sha'][:12])}</code> · {html.escape(report['generated_at'])}</p>
</header>
<main>
<section id="business-context">
<h2>Why this change exists</h2>
<p class="lead">{inline(context['summary'])}</p>
<dl class="points">"""]
    for point in context["points"]:
        cited = ", ".join(
            f'<a href="{html.escape(sources[s]["url"])}">{html.escape(s)}</a>' if sources[s].get("url") else html.escape(s)
            for s in point["sources"])
        out.append(f"<dt>{inline(point['topic'])} {badge('basis', point['basis'])}</dt>"
                   f"<dd>{inline(point['text'])}{f' <span class=cite>[{cited}]</span>' if cited else ''}</dd>")
    out.append("</dl>")
    if context["sources"]:
        out.append('<h3>Sources</h3><ul class="sources">')
        for source in context["sources"]:
            label = inline(source["label"])
            if source.get("url"):
                label = f'<a href="{html.escape(source["url"])}">{label}</a>'
            out.append(f"<li><strong>{html.escape(source['id'])}</strong> {label}</li>")
        out.append("</ul>")
    if context["gaps"]:
        out.append('<h3>Context gaps</h3><ul>' + "".join(f"<li>{inline(g)}</li>" for g in context["gaps"]) + "</ul>")
    out.append("</section>")

    standing = [f for f in findings if f["status"] != "accepted-deferral"]
    outcome = report["outcome"]
    out.append(f'<section id="summary"><h2>Summary</h2><p class="outcome">'
               f'{badge("outcome", outcome["status"], OUTCOMES[outcome["status"]])} {inline(outcome["summary"])}</p><table><thead><tr><th>Class</th>'
               + "".join(f"<th>{s}</th>" for s in SEVERITIES) + "<th>Required</th><th>Optional</th></tr></thead><tbody>")
    for name in CLASSES:
        group = [f for f in standing if f["class"] == name]
        if not group:
            continue
        cells = "".join(f"<td>{sum(f['severity'] == s for f in group) or ''}</td>" for s in SEVERITIES)
        required = sum(f["action"] == "required" for f in group)
        out.append(f'<tr><th><a href="#class-{name}">{name}</a></th>{cells}<td>{required or ""}</td>'
                   f'<td>{(len(group) - required) or ""}</td></tr>')
    if not standing:
        out.append(f'<tr><td colspan="{len(SEVERITIES) + 3}">No standing findings.</td></tr>')
    out.append(f"</tbody></table><p>{len(report['questions'])} open question(s) · "
               f"{len(findings) - len(standing)} accepted deferral(s)</p></section>")

    order = {"required": 0, "optional": 1}
    for name in CLASSES:
        group = sorted((f for f in findings if f["class"] == name),
                       key=lambda f: (f["status"] == "accepted-deferral", order[f["action"]], SEVERITIES.index(f["severity"])))
        if not group:
            continue
        out.append(f'<section id="class-{name}" class="findings"><h2>{name.capitalize()} <span class="count">{len(group)}</span></h2>')
        for f in group:
            css_class = "finding is-required" if f["action"] == "required" and f["status"] != "accepted-deferral" else "finding"
            out.append(f'<article class="{css_class}" id="{html.escape(f["id"])}">'
                       f'<h3><span class="fid">{html.escape(f["id"])}</span> {inline(f["title"])}</h3>'
                       f'<p class="tags">{badge("severity", f["severity"])} {badge("action", f["action"])} '
                       f'{badge("status", f["status"], f["status"].replace("-", " "))}</p>')
            if f["locations"]:
                out.append('<p class="locations">' + " ".join(location_link(pr, l) for l in f["locations"]) + "</p>")
            out.append(f"<dl><dt>Affected</dt><dd>{inline(f['affected'])}</dd>"
                       f"<dt>Impact</dt><dd>{inline(f['impact'])}</dd>"
                       f"<dt>Recommendation</dt><dd>{inline(f['recommendation'])}</dd>")
            if f.get("feedback"):
                out.append(f"<dt>Existing feedback</dt><dd>{inline(f['feedback'])}</dd>")
            out.append("</dl>")
            if f["evidence"]:
                out.append(f"<details><summary>Evidence for {html.escape(f['id'])}</summary><ul>" + "".join(
                    f"<li><span class=role>{html.escape(e['role'])}</span> <code>{html.escape(e['location'])}</code> "
                    f"{inline(e['claim'])}</li>" for e in f["evidence"]) + "</ul></details>")
            out.append("</article>")
        out.append("</section>")
    if not findings:
        out.append('<section class="findings"><h2>Findings</h2><p>No supported findings.</p></section>')

    if report["questions"]:
        out.append('<section id="questions"><h2>Open questions</h2>')
        for q in report["questions"]:
            out.append(f'<article class="question" id="{html.escape(q["id"])}"><h3><span class="fid">{html.escape(q["id"])}</span> '
                       f'{inline(q["question"])}</h3><p><code>{html.escape(q["location"])}</code></p>'
                       f'<p><strong>Needed evidence:</strong> {inline(q["needed_evidence"])}</p></article>')
        out.append("</section>")

    out.append('<section id="basis"><h2>Review basis</h2><h3>Engines</h3><ul>' + "".join(
        f"<li>{badge('engine', e['status'])} <strong>{html.escape(e['name'])}</strong> {inline(e['detail'])}</li>"
        for e in report["engines"]) + "</ul>")
    if report["checks"]:
        out.append("<h3>Checks</h3><ul>" + "".join(
            f"<li>{badge('check', c['result'])} <code>{html.escape(c['command'])}</code> {inline(c['outcome'])}</li>"
            for c in report["checks"]) + "</ul>")
    out.append(f"<h3>Coverage</h3><p>{len(report['coverage']) - len(gaps(report))} of {len(report['coverage'])} "
               "changed path(s) fully reviewed.</p>")
    if gaps(report):
        out.append("<ul>" + "".join(f"<li>{badge('coverage', g['status'])} <code>{html.escape(g['path'])}</code> "
                                    f"{inline(g['note'])}</li>" for g in gaps(report)) + "</ul>")
    out.append("</section></main>\n</body>\n</html>\n")
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="report.json")
    parser.add_argument("--output", required=True, type=Path, help="the HTML file to write")
    args = parser.parse_args()
    try:
        report = validate(json.loads(args.input.read_text()))
        page = render(report, CSS.read_text())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # A per-run temporary file keeps concurrent renders from replacing each other's source.
        descriptor, temporary = tempfile.mkstemp(dir=args.output.parent, prefix=args.output.name + ".", suffix=".tmp")
        try:
            # mkstemp's owner-only mode stays: the report can summarize private tickets.
            with os.fdopen(descriptor, "w") as handle:
                handle.write(page)
            os.replace(temporary, args.output)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        print(json.dumps({"output": str(args.output.resolve())}))
        return 0
    except (ReportError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"report rendering stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
