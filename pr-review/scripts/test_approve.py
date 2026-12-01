from __future__ import annotations

import copy
import json
import os
import subprocess
import unittest
from unittest import mock

from approve import ApproveError, GitHub, RejectedError, approve
from test_render_report import REPORT
from test_support import ReviewFixture


class FakeGitHub:
    def __init__(self, fixture):
        self.f = fixture
        self.actor = 'reviewer'
        self.author = 'author'
        self.base = fixture.base
        self.merge_base = fixture.base
        self.base_ref = 'baseline'
        self.head = fixture.head
        self.pr_state = 'open'
        self.reviews = []
        self.unresolved_mine = False
        self.many_threads = False
        self.reject = False
        self.lose_response = False
        self.fail_reads_after_write = False
        self.move_head_after_write = False
        self.timeout_write = False
        self.reject_read_back = False
        self.retarget_after_threads = False
        self.fail_pr_read_after_write = False
        self.malformed_pr_after_write = False
        self.timeout_before_write = False
        self.calls = []

    def call(self, endpoint, payload=None, paginate=False):
        self.calls.append((endpoint, payload))
        if endpoint == 'user':
            return {'login': self.actor}
        if endpoint.endswith('/pulls/12'):
            if self.fail_pr_read_after_write and self.writes():
                raise ApproveError('simulated PR read failure')
            if self.malformed_pr_after_write and self.writes():
                return {'state': 'open', 'user': {'login': self.author}, 'head': None}
            return {'state': self.pr_state, 'user': {'login': self.author}, 'head': {'sha': self.head},
                    'base': {'sha': self.base, 'ref': self.base_ref}}
        if '/compare/' in endpoint:
            return {'merge_base_commit': {'sha': self.merge_base}}
        if endpoint.endswith('/reviews?per_page=100'):
            if self.fail_reads_after_write and any(e.endswith('/reviews') and p for e, p in self.calls):
                raise ApproveError('simulated read failure')
            return [dict(r) for r in self.reviews]
        if endpoint == 'graphql':
            author = {'login': self.actor}
            nodes = ([{'id': 'PRRT_mine', 'isResolved': False, 'comments': {'nodes': [{'author': author}]}}]
                     if self.unresolved_mine else [])
            nodes.append({'id': 'PRRT_other', 'isResolved': False, 'comments': {'nodes': [{'author': {'login': 'other'}}]}})
            if self.retarget_after_threads:
                self.base_ref = 'release/other'
            return {'data': {'repository': {'pullRequest': {'reviewThreads': {
                'pageInfo': {'hasNextPage': self.many_threads}, 'nodes': nodes}}}}}
        if endpoint.endswith('/reviews') and payload is not None:
            assert payload == {'commit_id': self.f.head, 'event': 'APPROVE'}
            if self.timeout_before_write:
                raise subprocess.TimeoutExpired('gh', 120)
            if self.reject:
                raise RejectedError('HTTP 422: Unprocessable Entity')
            review = {'id': 31, 'state': 'APPROVED', 'commit_id': payload['commit_id'], 'user': {'login': self.actor},
                      'body': ''}
            self.reviews.append(review)
            if self.move_head_after_write:
                self.head = 'd' * 40
            if self.lose_response:
                raise ApproveError('simulated lost response after approval')
            if self.timeout_write:
                raise subprocess.TimeoutExpired('gh', 120)
            return dict(review)
        if endpoint.endswith('/reviews/31'):
            if self.reject_read_back:
                raise RejectedError('HTTP 404: Not Found')
            return dict(self.reviews[-1])
        raise AssertionError((endpoint, payload))

    def writes(self):
        return [(e, p) for e, p in self.calls if p and e != 'graphql']


class ApproveTests(unittest.TestCase):
    def setUp(self):
        self.f = ReviewFixture()
        self.addCleanup(self.f.close)
        self.api = FakeGitHub(self.f)
        self.receipt = self.f.root / 'approval.json'
        self.report = self.f.root / 'report.json'
        self.data = copy.deepcopy(REPORT)
        self.data['pr'].update(url='https://github.com/example-org/target/pull/12', head_sha=self.f.head,
                               base_ref='baseline', merge_base_sha=self.f.base)
        self.data['outcome']['status'] = 'approved'
        self.data['findings'] = [f for f in self.data['findings'] if f['action'] == 'optional']
        self.data['questions'] = []
        self.data['coverage'] = [{'path': 'src/example.py', 'status': 'reviewed'}]
        self.write_report()

    def write_report(self):
        self.report.write_text(json.dumps(self.data))

    def approve(self, nonblocking=()):
        return approve(self.f.snapshot, 'reviewer', self.receipt, self.report, list(nonblocking), self.api)

    def test_a_report_that_is_not_clean_or_not_this_review_refuses_before_any_call(self):
        cases = [({'questions': REPORT['questions']}, 'not supported'),
                 ({'pr': {**self.data['pr'], 'head_sha': 'e' * 40}}, 'another PR, head, base branch'),
                 ({'pr': {**self.data['pr'], 'base_ref': 'release'}}, 'another PR, head, base branch'),
                 ({'coverage': []}, r"missing \['src/example.py'\]"),
                 ({'coverage': [{'path': 'src/example.py', 'status': 'reviewed'},
                                {'path': 'src/other.py', 'status': 'reviewed'}]}, r"extra \['src/other.py'\]")]
        for change, message in cases:
            with self.subTest(message=message):
                self.data.update(copy.deepcopy(change))
                self.write_report()
                with self.assertRaisesRegex(Exception, message):
                    self.approve()
                self.assertEqual(self.api.calls, [])
                self.setUp()

    def test_clean_review_approves_the_frozen_head_once(self):
        state = self.approve()

        self.assertEqual(state['status'], 'APPROVED')
        self.assertEqual(self.api.writes(), [('repos/example-org/target/pulls/12/reviews',
                                              {'commit_id': self.f.head, 'event': 'APPROVE'})])
        self.approve()
        self.assertEqual(len(self.api.writes()), 1)

    def test_an_existing_approval_of_the_head_is_recorded_without_writing(self):
        self.api.reviews = [{'id': 9, 'state': 'APPROVED', 'commit_id': self.f.head, 'user': {'login': 'reviewer'},
                             'body': 'LGTM'}]

        state = self.approve()

        self.assertEqual((state['status'], state['review_id']), ('APPROVED', 9))
        self.assertEqual(self.api.writes(), [])

    def test_only_the_actors_latest_formal_review_counts_as_an_existing_approval(self):
        approval = {'id': 9, 'state': 'APPROVED', 'commit_id': self.f.head, 'user': {'login': 'reviewer'}}
        cases = [('CHANGES_REQUESTED', 31, 1), ('COMMENTED', 9, 0)]
        for later, review_id, writes in cases:
            with self.subTest(later=later):
                self.receipt.unlink(missing_ok=True)
                self.api = FakeGitHub(self.f)
                self.api.reviews = [{'id': 1, 'state': 'COMMENTED', 'user': None}, approval,
                                    {'id': 10, 'state': later, 'commit_id': self.f.head, 'user': {'login': 'reviewer'}}]

                state = self.approve()

                self.assertEqual((state['status'], state['review_id'], len(self.api.writes())),
                                 ('APPROVED', review_id, writes))

    def test_the_actors_unresolved_threads_block_unless_judged_optional(self):
        self.api.unresolved_mine = True
        with self.assertRaisesRegex(ApproveError, 'PRRT_mine'):
            self.approve()
        self.assertEqual(self.api.writes(), [])

        self.assertEqual(self.approve(nonblocking=['PRRT_mine'])['status'], 'APPROVED')

    def test_base_tip_may_move_while_the_merge_base_holds(self):
        self.api.base = 'b' * 40
        self.assertEqual(self.approve()['status'], 'APPROVED')

        self.receipt.unlink()
        self.api = FakeGitHub(self.f)
        self.api.base, self.api.merge_base = 'b' * 40, 'c' * 40
        with self.assertRaisesRegex(ApproveError, 'merge-base changed'):
            self.approve()

    def test_drift_ownership_and_limits_block_before_writing(self):
        cases = [('head', '0' * 40, 'head moved'), ('base_ref', 'release/other', 'base branch'),
                 ('author', 'reviewer', 'authored'), ('many_threads', True, '100 review threads'),
                 ('actor', 'another-user', "'another-user', not the intended actor 'reviewer'"),
                 ('pr_state', 'closed', 'closed'),
                 ('reviews', [{'id': 4, 'state': 'PENDING', 'user': {'login': 'reviewer'}}], 'unsubmitted review')]
        for field, value, message in cases:
            with self.subTest(message=message):
                self.receipt.unlink(missing_ok=True)
                self.api = FakeGitHub(self.f)
                setattr(self.api, field, value)
                with self.assertRaisesRegex(ApproveError, message):
                    self.approve()
                self.assertEqual(self.api.writes(), [])

    def test_definite_rejection_clears_the_uncertainty_marker(self):
        self.api.reject = True
        with self.assertRaises(RejectedError):
            self.approve()
        self.assertNotIn('pending_operation', json.loads(self.receipt.read_text()))

    def test_a_lost_response_is_settled_by_reading_the_actors_reviews(self):
        for flag in ('lose_response', 'timeout_write', 'reject_read_back'):
            with self.subTest(flag=flag):
                self.receipt.unlink(missing_ok=True)
                self.api = FakeGitHub(self.f)
                setattr(self.api, flag, True)
                self.assertEqual(self.approve()['status'], 'APPROVED')
                self.assertEqual(len(self.api.writes()), 1)

    def test_an_unreadable_outcome_keeps_its_marker_and_is_not_repeated(self):
        self.api.lose_response = self.api.fail_reads_after_write = True
        with self.assertRaisesRegex(ApproveError, 'reviews are unreadable'):
            self.approve()
        self.assertEqual(json.loads(self.receipt.read_text())['pending_operation'], 'approve')

        with self.assertRaisesRegex(ApproveError, 'outcome is uncertain'):
            self.approve()
        self.assertEqual(len(self.api.writes()), 1)

    def test_a_head_that_moves_during_the_write_is_reported(self):
        self.api.move_head_after_write = True
        self.assertEqual(self.approve()['moved_after_approval'], 'the PR head moved')

    def test_a_retarget_during_the_preflight_reads_stops_before_writing(self):
        self.api.retarget_after_threads = True
        with self.assertRaisesRegex(ApproveError, 'base branch changed during the preflight'):
            self.approve()
        self.assertEqual(self.api.writes(), [])

    def test_an_unreadable_pr_after_a_confirmed_approval_keeps_the_approval(self):
        for flag in ('fail_pr_read_after_write', 'malformed_pr_after_write'):
            with self.subTest(flag=flag):
                self.receipt.unlink(missing_ok=True)
                self.api = FakeGitHub(self.f)
                setattr(self.api, flag, True)

                state = self.approve()

                self.assertEqual(state['status'], 'APPROVED')
                self.assertTrue(state['moved_after_approval'].startswith('unknown'))
                self.assertNotIn('pending_operation', json.loads(self.receipt.read_text()))

    def test_a_timed_out_write_with_no_visible_approval_stays_uncertain(self):
        self.api.timeout_before_write = True
        with self.assertRaisesRegex(ApproveError, 'no approval is visible yet'):
            self.approve()
        self.assertEqual(json.loads(self.receipt.read_text())['pending_operation'], 'approve')

        with self.assertRaisesRegex(ApproveError, 'outcome is uncertain'):
            self.approve()
        self.assertEqual(len(self.api.writes()), 1)

    def test_a_receipt_from_another_actor_or_head_is_refused(self):
        self.receipt.write_text(json.dumps({'identity': {'target': {}, 'actor': 'reviewer'}}))
        with self.assertRaisesRegex(ApproveError, 'different actor'):
            self.approve()


class TokenBindingTests(unittest.TestCase):
    def test_the_client_requires_the_token_variable_gh_reads_for_the_host(self):
        cases = [('github.com', 'GH_TOKEN', 'GH_ENTERPRISE_TOKEN'),
                 ('octo.ghe.com', 'GH_TOKEN', 'GH_ENTERPRISE_TOKEN'),
                 ('ghes.example.com', 'GH_ENTERPRISE_TOKEN', 'GH_TOKEN')]
        for host, bound, other in cases:
            with self.subTest(host=host), mock.patch.dict(os.environ):
                os.environ.pop(bound, None)
                os.environ[other] = 'canary-other'
                with self.assertRaisesRegex(ApproveError, f'{bound} for {host}'):
                    GitHub(host)
                os.environ[bound] = 'canary-bound'
                self.assertEqual(GitHub(host).host, host)


if __name__ == '__main__':
    unittest.main()
