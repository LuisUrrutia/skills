from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from render_report import CSS, ReportError, approval_blockers, render, validate

SCRIPT = Path(__file__).resolve().parent / 'render_report.py'


def finding(**overrides):
    return {'id': 'C1', 'title': 'Retry duplicates a `charge` write', 'class': 'correctness', 'severity': 'high',
            'action': 'required', 'status': 'new',
            'locations': [{'path': 'src/pay.ts', 'line': 48}, {'path': 'src/old.ts', 'line': 3, 'side': 'LEFT'}],
            'affected': 'Requests retried after a timeout.', 'impact': 'A customer is charged twice.',
            'evidence': [{'role': 'producer', 'location': 'src/pay.ts:48', 'claim': 'Writes before the guard.'}],
            'recommendation': 'Required: keep the idempotency check before writing.', **overrides}


REPORT = {
    'pr': {'url': 'https://github.com/example-org/target/pull/12', 'number': 12, 'title': 'Retry <failed> payments',
           'author': 'author', 'repository': 'example-org/target', 'base_ref': 'main', 'merge_base_sha': 'a' * 40,
           'head_ref': 'feature', 'head_sha': 'b' * 40},
    'generated_at': '2026-11-30T12:00:00Z',
    'outcome': {'status': 'not-approved', 'summary': 'One required finding stands.'},
    'business_context': {
        'summary': 'Merchants lose revenue when a card payment fails on a transient network error.',
        'points': [{'topic': 'Problem', 'text': 'Transient failures end the sale.', 'basis': 'stated', 'sources': ['S1']},
                   {'topic': 'Who benefits', 'text': 'Merchants with flaky terminals.', 'basis': 'inferred',
                    'sources': []}],
        'sources': [{'id': 'S1', 'label': 'PAY-12 Retry failed payments', 'url': 'https://tracker.example/PAY-12'}],
        'gaps': ['The parent epic was not readable.']},
    'findings': [finding(),
                 finding(id='C2', title='Rename the retry helper', **{'class': 'maintainability'}, severity='low',
                         action='optional', status='already-raised', feedback='Raised by another reviewer.'),
                 finding(id='C3', title='Backoff is unbounded', status='accepted-deferral',
                         feedback='Deferred to PAY-99, confirmed by the author.')],
    'questions': [{'id': 'Q1', 'location': 'src/pay.ts', 'question': 'Can the gateway replay a charge?',
                   'needed_evidence': 'The gateway idempotency contract.'}],
    'checks': [{'result': 'pass', 'command': 'pnpm test', 'outcome': '42 tests passed.'}],
    'coverage': [{'path': 'src/old.ts', 'status': 'reviewed'}, {'path': 'src/pay.ts', 'status': 'reviewed'}],
    'feedback_complete': True,
    'engines': [{'name': 'Codex', 'status': 'succeeded', 'detail': 'xhigh, 12 min.'},
                {'name': 'Claude', 'status': 'succeeded', 'detail': 'xhigh, 15 min.'}],
}


class RenderReportTests(unittest.TestCase):
    def test_business_context_comes_first_and_findings_group_by_class(self):
        page = render(validate(copy.deepcopy(REPORT)), CSS.read_text())

        context = page.index('id="business-context"')
        self.assertLess(context, page.index('id="summary"'))
        self.assertLess(page.index('id="class-correctness"'), page.index('id="class-maintainability"'))
        self.assertLess(page.index('id="C1"'), page.index('id="C3"'), 'accepted deferrals sort last in their class')
        self.assertIn('Retry &lt;failed&gt; payments', page)
        self.assertIn('<code>charge</code>', page)
        self.assertIn('href="https://github.com/example-org/target/blob/' + 'b' * 40 + '/src/pay.ts#L48"', page)
        self.assertLess(context, page.index('class="outcome"'), 'the business context comes before the outcome')
        self.assertIn('/blob/' + 'a' * 40 + '/src/old.ts#L3', page)
        self.assertIn('href="https://tracker.example/PAY-12"', page)
        self.assertIn('1 accepted deferral(s)', page)
        self.assertIn('<article class="finding is-required" id="C1">', page)
        self.assertIn('<article class="finding" id="C3">', page)

    def test_stated_context_needs_a_known_source(self):
        cases = [(['S9'], 'stated', 'unknown sources'), ([], 'stated', 'cites no source')]
        for sources, basis, message in cases:
            with self.subTest(message=message):
                report = copy.deepcopy(REPORT)
                report['business_context']['points'][0].update(sources=sources, basis=basis)
                with self.assertRaisesRegex(ReportError, message):
                    validate(report)

    def clean(self):
        report = copy.deepcopy(REPORT)
        report['outcome']['status'] = 'approved'
        report['findings'] = [f for f in report['findings'] if f['action'] == 'optional' or f['status'] == 'accepted-deferral']
        report['questions'] = []
        return report

    def test_approved_outcome_requires_a_clean_complete_review(self):
        self.assertEqual(approval_blockers(validate(self.clean())), [])
        cases = [('questions', REPORT['questions'], 'question'),
                 ('findings', REPORT['findings'], 'required finding'),
                 ('feedback_complete', False, 'feedback'),
                 ('coverage', [{'path': 'src/pay.ts', 'status': 'unreadable', 'note': 'Binary diff.'}],
                  'not fully reviewed'),
                 ('engines', REPORT['engines'][:1], 'Codex and Claude'),
                 ('engines', [REPORT['engines'][0], {**REPORT['engines'][1], 'status': 'failed'}], 'Codex and Claude')]
        for (field, value, message), status in ((case, status) for case in cases
                                                for status in ('approved', 'approval-pending')):
            with self.subTest(field=field, message=message, status=status):
                report = self.clean()
                report['outcome']['status'] = status
                report[field] = copy.deepcopy(value)
                with self.assertRaisesRegex(ReportError, message):
                    validate(report)

    def test_incomplete_outcome_needs_a_failed_engine_or_unread_feedback(self):
        report = copy.deepcopy(REPORT)
        report['outcome']['status'] = 'incomplete'
        with self.assertRaisesRegex(ReportError, 'incomplete outcome'):
            validate(report)
        report['feedback_complete'] = False
        validate(report)

    def test_source_links_and_finding_links_are_safe(self):
        report = copy.deepcopy(REPORT)
        report['business_context']['sources'][0]['url'] = 'javascript:alert(1)'
        with self.assertRaisesRegex(ReportError, 'http or https'):
            validate(report)
        report = copy.deepcopy(REPORT)
        report['findings'][0]['locations'] = [{'path': 'docs/a b#c.md', 'line': 2}]
        self.assertIn('/docs/a%20b%23c.md#L2', render(validate(report), ''))

    def test_context_without_a_supported_point_needs_gaps(self):
        report = copy.deepcopy(REPORT)
        report['business_context']['points'] = []
        validate(report)
        report['business_context']['gaps'] = []
        with self.assertRaisesRegex(ReportError, 'gaps that explain'):
            validate(report)

    def test_schema_rejects_unknown_enumerations_and_fields(self):
        cases = [(('findings', 0, 'class'), 'style', 'class must be one of'),
                 (('findings', 0, 'severity'), 'critical', 'severity must be one of'),
                 (('findings', 0, 'extra'), 'x', 'unknown fields'),
                 (('findings', 1, 'feedback'), None, 'feedback must be'),
                 (('outcome', 'status'), 'done', 'outcome.status'),
                 (('pr', 'number'), 13, 'whose number is pr.number'),
                 (('findings', 0, 'evidence'), [], 'at least one entry'),
                 (('business_context', 'points', 0, 'sources'), [['S1']], 'source IDs'),
                 (('business_context', 'sources'), [{'id': 'S1', 'label': 'a'}, {'id': 'S1', 'label': 'b'}], 'repeats'),
                 (('coverage', 1, 'status'), 'partial', 'note must be'),
                 (('coverage', 1, 'path'), 'src/old.ts', 'path repeats')]
        for path, value, message in cases:
            with self.subTest(message=message):
                report = copy.deepcopy(REPORT)
                node = report
                for key in path[:-1]:
                    node = node[key]
                if value is None:
                    node.pop(path[-1])
                else:
                    node[path[-1]] = value
                with self.assertRaisesRegex(ReportError, message):
                    validate(report)

    def test_cli_writes_the_page_and_reports_failures(self):
        with tempfile.TemporaryDirectory() as temp:
            source, output = Path(temp) / 'report.json', Path(temp) / 'out' / 'pr-12.html'
            source.write_text(json.dumps(REPORT))
            result = subprocess.run([sys.executable, SCRIPT, '--input', source, '--output', output],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(output.read_text().startswith('<!doctype html>'))
            self.assertEqual(sorted(p.name for p in output.parent.iterdir()), ['pr-12.html'])
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)

            source.write_text(json.dumps({**REPORT, 'findings': 'none'}))
            result = subprocess.run([sys.executable, SCRIPT, '--input', source, '--output', output],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn('findings must be an array', result.stderr)


if __name__ == '__main__':
    unittest.main()
