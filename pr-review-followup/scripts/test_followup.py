from __future__ import annotations

import fcntl
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from followup import FollowupError, begin, record, state, triage

PR = 'https://github.com/example-org/api/pull/12'
HEAD = 'a' * 40
MERGE_BASE = 'd' * 40


class FakeGitHub:
    def __init__(self):
        self.actor = 'reviewer'
        self.author = 'author'
        self.pr_state = 'OPEN'
        self.head = HEAD
        self.base_ref = 'main'
        self.merge_base = MERGE_BASE
        self.reviews = []
        self.calls = []

    def call(self, endpoint, payload=None):
        self.calls.append((endpoint, payload))
        if endpoint == 'user':
            return {'login': self.actor}
        if endpoint == 'graphql':
            return {'data': {'repository': {'pullRequest': {
                'state': self.pr_state, 'headRefOid': self.head, 'baseRefName': self.base_ref,
                'baseRefOid': 'e' * 40, 'author': {'login': self.author}}}}}
        if endpoint == f"repos/example-org/api/compare/{'e' * 40}...{self.head}":
            return {'merge_base_commit': {'sha': self.merge_base}}
        if endpoint.endswith('/reviews?per_page=100'):
            return self.reviews
        raise AssertionError((endpoint, payload))


class FollowupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state_file = self.root / 'state.json'
        self.snapshot = self.root / 'snapshot.json'
        self.write_snapshot(HEAD)
        self.report = self.root / 'example-org-api-pr-12-aaaaaaaaaaaa.html'
        self.report.write_text('<!doctype html>')
        self.api = FakeGitHub()

    def write_snapshot(self, head, base='main', url=PR, merge_base=MERGE_BASE):
        self.snapshot.write_text(json.dumps({'target': {'url': url, 'head': head, 'base_name': base},
                                             'merge_base': merge_base}))

    def triage(self):
        return triage(PR, 'reviewer', self.state_file, self.api)

    def record(self, complete=True, clean=None, standing=0, questions=0, report=None, outcome=None):
        clean = complete and not standing and not questions if clean is None else clean
        outcome = outcome or ('not-approved' if complete else 'incomplete')
        return record(PR, 'reviewer', self.state_file, self.snapshot, complete, clean, standing, questions,
                      report or self.report, outcome=outcome)

    def test_a_handed_over_review_needs_no_second_run(self):
        self.record(standing=1)

        self.assertEqual(self.triage()['verdict'], 'quiet')
        view = state(PR, 'reviewer', self.state_file, self.api)
        self.assertEqual((view['review_current'], view['review']['standing'], view['reports']),
                         (True, 1, [str(self.report)]))
        self.assertEqual([p for _, p in self.api.calls if p and 'query' not in p], [])

    def test_a_new_follow_up_acts_then_a_new_head_base_or_merge_base_acts_again(self):
        self.assertEqual(self.triage()['verdict'], 'act')
        self.record(standing=1)
        for field, value in (('head', 'b' * 40), ('base_ref', 'release'), ('merge_base', 'f' * 40)):
            with self.subTest(field=field):
                self.api = FakeGitHub()
                setattr(self.api, field, value)
                self.assertEqual(self.triage()['verdict'], 'act')

    def test_a_pending_review_does_not_block_the_new_heads_report(self):
        self.api.reviews = [{'state': 'PENDING', 'user': {'login': 'reviewer'}}]
        self.assertEqual(self.triage()['verdict'], 'act')
        self.assertTrue(state(PR, 'reviewer', self.state_file, self.api)['pending_review'])

    def begin(self):
        return begin(PR, 'reviewer', self.state_file, self.api.head, api=self.api)['run']

    def expire(self, run):
        data = json.loads(self.state_file.read_text())
        data['runs'][run]['started_at'] = (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()
        self.state_file.write_text(json.dumps(data))

    def test_a_review_in_progress_is_not_started_twice_until_it_goes_stale(self):
        run = self.begin()
        self.assertEqual(self.triage()['verdict'], 'quiet')
        with self.assertRaisesRegex(FollowupError, 'do not start a second review'):
            self.begin()

        self.expire(run)
        self.assertEqual(self.triage()['verdict'], 'act')
        self.begin()

    def test_claims_are_kept_per_comparison(self):
        self.begin()
        self.api.base_ref = 'release'
        self.assertEqual(self.triage()['verdict'], 'act')
        self.begin()

        self.api.base_ref = 'main'

        self.assertEqual(self.triage()['verdict'], 'quiet')
        with self.assertRaisesRegex(FollowupError, 'do not start a second review'):
            self.begin()

    def test_a_handed_over_review_leaves_another_comparisons_claim(self):
        self.api.head = 'b' * 40
        self.begin()

        self.record(standing=1)

        self.assertEqual(self.triage()['verdict'], 'quiet')
        with self.assertRaisesRegex(FollowupError, 'do not start a second review'):
            self.begin()

    def test_a_run_releases_its_own_claim_when_the_pr_moved_before_its_snapshot(self):
        run = self.begin()
        self.write_snapshot(HEAD, merge_base='f' * 40)

        record(PR, 'reviewer', self.state_file, self.snapshot, True, True, 0, 0, self.report, run, 'not-approved')

        self.assertEqual(self.triage()['verdict'], 'act')

    def test_an_expired_run_finishing_late_does_not_replace_the_newer_result(self):
        late = self.begin()
        self.expire(late)
        newer = self.begin()
        late_report = self.root / 'late.html'
        late_report.write_text('<!doctype html>')
        record(PR, 'reviewer', self.state_file, self.snapshot, True, True, 0, 0, self.report, newer, 'not-approved')

        result = record(PR, 'reviewer', self.state_file, self.snapshot, True, False, 1, 0, late_report, late,
                        'not-approved')

        view = state(PR, 'reviewer', self.state_file, self.api)
        self.assertEqual((result['recorded_current'], view['review']['run'], view['reports']),
                         (False, newer, [str(self.report), str(late_report)]))

    def test_a_late_run_keeps_the_newer_recorded_review(self):
        self.api.head = 'b' * 40
        self.write_snapshot('b' * 40)
        self.record()
        self.write_snapshot(HEAD)

        self.record(standing=1)

        self.assertEqual(self.triage()['verdict'], 'quiet')
        self.assertTrue(state(PR, 'reviewer', self.state_file, self.api)['clean_unapproved'])

    def test_state_from_the_comment_era_helper_does_not_count_as_a_report(self):
        self.state_file.write_text(json.dumps({'pr': PR, 'actor': 'reviewer', 'reviewed': {
            'head': HEAD, 'base_ref': 'main', 'complete': True, 'standing': 0, 'questions': 0}}))

        self.assertEqual(self.triage()['verdict'], 'act')
        self.assertFalse(state(PR, 'reviewer', self.state_file, self.api)['clean_unapproved'])

    def test_an_uncertain_approval_is_not_reported_as_refused(self):
        self.record(outcome='approval-pending')

        view = state(PR, 'reviewer', self.state_file, self.api)

        self.assertEqual((view['approval_uncertain'], view['clean_unapproved']), (True, False))
        with self.assertRaisesRegex(FollowupError, 'cannot end approval-pending'):
            self.record(standing=1, outcome='approval-pending')

    def test_only_a_clean_review_is_reported_clean(self):
        self.record(clean=False)
        self.assertFalse(state(PR, 'reviewer', self.state_file, self.api)['clean_unapproved'])
        with self.assertRaisesRegex(FollowupError, 'clean review must be complete'):
            self.record(standing=1, clean=True)

    def test_stop_verdicts_and_a_clean_review_left_unapproved(self):
        self.record()
        self.assertTrue(state(PR, 'reviewer', self.state_file, self.api)['clean_unapproved'])
        for field, value in (('pr_state', 'MERGED'),
                             ('reviews', [{'state': 'APPROVED', 'commit_id': HEAD, 'user': {'login': 'reviewer'}}])):
            with self.subTest(field=field):
                self.api = FakeGitHub()
                setattr(self.api, field, value)
                self.assertEqual(self.triage()['verdict'], 'stop')
        self.assertTrue(state(PR, 'reviewer', self.state_file, self.api)['done'])

    def test_only_the_reviewers_latest_formal_review_approves(self):
        approval = {'state': 'APPROVED', 'commit_id': HEAD, 'user': {'login': 'reviewer'}}
        for later, verdict in (('CHANGES_REQUESTED', 'act'), ('COMMENTED', 'stop')):
            with self.subTest(later=later):
                self.api.reviews = [{'state': 'COMMENTED', 'user': None}, approval,
                                    {'state': later, 'commit_id': HEAD, 'user': {'login': 'reviewer'}}]
                self.assertEqual(self.triage()['verdict'], verdict)

    def test_an_approval_recorded_for_another_base_does_not_cover_a_retarget(self):
        self.api.reviews = [{'state': 'APPROVED', 'commit_id': HEAD, 'user': {'login': 'reviewer'}}]
        self.record(outcome='approved')
        self.api.base_ref = 'release'
        self.assertEqual(self.triage()['verdict'], 'act')
        self.assertFalse(state(PR, 'reviewer', self.state_file, self.api)['done'])

        self.write_snapshot(HEAD, base='release')
        self.record(outcome='approved')

        self.assertEqual(self.triage()['verdict'], 'stop')

    def test_guards_refuse_the_wrong_actor_author_and_state_file(self):
        for field, value, message in (('actor', 'someone', 'differs from the reviewer'),
                                      ('author', 'reviewer', 'authored this PR')):
            with self.subTest(message=message):
                self.api = FakeGitHub()
                setattr(self.api, field, value)
                with self.assertRaisesRegex(FollowupError, message):
                    self.triage()
        self.state_file.write_text(json.dumps({'pr': 'https://github.com/x/y/pull/1', 'actor': 'reviewer'}))
        with self.assertRaisesRegex(FollowupError, 'state file belongs'):
            self.triage()

    def test_record_needs_a_rendered_report_and_the_same_pr(self):
        with self.assertRaisesRegex(FollowupError, 'no report'):
            self.record(report=self.root / 'missing.html')
        self.write_snapshot(HEAD, url='https://github.com/x/y/pull/3')
        with self.assertRaisesRegex(FollowupError, 'another PR'):
            self.record()

    def test_begin_refuses_a_moved_head(self):
        with self.assertRaisesRegex(FollowupError, 'head moved'):
            begin(PR, 'reviewer', self.state_file, 'c' * 40, api=self.api)

    def test_a_held_lock_refuses_a_concurrent_command(self):
        with self.state_file.with_name(self.state_file.name + '.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(FollowupError, 'another follow-up operation'):
                self.record()

    def test_cli_reports_a_stopped_step(self):
        script = Path(__file__).with_name('followup.py')
        result = subprocess.run([sys.executable, script, 'state', '--pr', 'not-a-url', '--actor', 'reviewer',
                                 '--state-file', self.state_file], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('not a pull request URL', result.stderr)


if __name__ == '__main__':
    unittest.main()
