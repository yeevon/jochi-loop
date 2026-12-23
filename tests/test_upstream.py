"""F-11: an agent sends work back to an earlier step by writing `upstream.json`."""
import json
import tempfile
import unittest

from jochi import runner as jochi
from tests.harness import RepoHarness, two_step_workflow
from tests.test_concurrent import ROSTER, REVIEW, ConcurrentCase, part

ONE = {'out/alpha/one.json': {'ok': True}}
TWO = {'out/alpha/two.json': {'ok': True}}
REPORT = {
    'owner': 'step1',
    'reason': 'The plan IDs are bare labels\n- with no source spans',
    'evidence': ['read out/alpha/one.json', 'no record has a span'],
}
UPSTREAM_FID = jochi.failure_id([{'owner': 'step1', 'check': 'upstream'}])


def chain(tmp, actions, queue=None):
    workflow = two_step_workflow()
    workflow['steps'][1]['after'] = ['step1']
    return RepoHarness(tmp, workflow=workflow, actions=actions, check_queue=queue)


class UpstreamReportTests(unittest.TestCase):
    def assert_never_committed(self, h):
        self.assertFalse((h.root / 'upstream.json').exists())
        self.assertEqual(h.git('log', '--all', '--format=%H', '--', 'upstream.json').strip(), '')

    def test_the_earlier_step_reruns_with_the_report_and_the_reporting_step_follows(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = chain(tmp, [
                {'write': ONE},
                {'write': {'upstream.json': REPORT}},
                {'write': {'out/alpha/one.json': {'ok': True, 'fixed': True}}},
                {'write': TWO},
            ], queue=[{'exit': 0}] * 4)
            out = []
            state = h.run(limit=10, out=out.append)
            self.assertEqual((state['stop_reason'], state['passes']), ('complete', 4))
            self.assertEqual(h.called_steps(), ['step1', 'step2', 'step1', 'step2'])
            self.assertEqual(state['steps']['step2']['attempt_history'][0]['outcome'], UPSTREAM_FID)
            self.assertIn(
                'Step step2 sent work back to step1: The plan IDs are bare labels - with no source spans', out
            )
            prompts = [call['prompt'] for call in h.calls()]
            self.assertIn('none (this step has no earlier steps, so it cannot send work back)', prompts[0])
            self.assertIn('Earlier steps this step builds on: `step1`', prompts[1])
            self.assertIn(
                '- step1 · upstream · The plan IDs are bare labels - with no source spans (reported by step2; '
                'evidence: read out/alpha/one.json; no record has a span)',
                prompts[2],
            )
            # The reporting pass skips its check: three check runs, one queued result left over.
            self.assertEqual(len(json.loads(h.queue_file.read_text(encoding='utf-8'))), 1)
            self.assert_never_committed(h)

    def test_an_invalid_report_is_dropped_and_fails_the_reporting_step(self):
        cases = [
            ('a later step', 'step1', {**REPORT, 'owner': 'step2'}, "owner 'step2' is not an earlier step of 'step1' (allowed: none)"),
            ('itself', 'step2', {**REPORT, 'owner': 'step2'}, "owner 'step2' is not an earlier step of 'step2' (allowed: step1)"),
            ('different case', 'step2', {**REPORT, 'owner': 'Step1'}, "owner 'Step1' is not an earlier step"),
            ('no owner', 'step2', {'reason': 'r', 'evidence': ['e']}, "missing non-empty 'owner'"),
            ('no evidence', 'step2', {**REPORT, 'evidence': []}, "missing non-empty 'evidence' list of strings"),
            ('blank reason', 'step2', {**REPORT, 'reason': ' '}, "missing non-empty 'reason'"),
            ('not an object', 'step2', ['step1'], 'root must be a JSON object'),
            ('not JSON', 'step2', '{not json', 'Expecting property name'),
        ]
        for label, reporter, content, problem in cases:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                actions = [{'write': ONE}] if reporter == 'step2' else []
                actions.append({'write': {'upstream.json': content, **(TWO if reporter == 'step2' else ONE)}})
                h = chain(tmp, actions, queue=[{'exit': 0}] * 2)
                out = []
                state = h.run(limit=1, out=out.append)
                self.assertEqual(state['stop_reason'], 'limit')
                entry = state['steps'][reporter]
                self.assertEqual(entry['status'], 'needs_retry')
                self.assertEqual((entry['findings'][0]['owner'], entry['findings'][0]['check']), (reporter, 'upstream'))
                self.assertIn(problem, entry['findings'][0]['reason'])
                self.assertTrue(any(line.startswith(f'Ignored invalid upstream.json from step {reporter}: ')
                                    and problem in line for line in out), out)
                if reporter == 'step2':
                    self.assertEqual(state['steps']['step1']['status'], 'passed')
                self.assert_never_committed(h)

    def test_an_owner_with_surrounding_spaces_is_trimmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = chain(tmp, [
                {'write': ONE}, {'write': {'upstream.json': {**REPORT, 'owner': ' step1\n'}}}, {'write': ONE},
            ], queue=[{'exit': 0}] * 3)
            state = h.run(limit=10, pause_after=3)
            self.assertEqual(state['steps']['step2']['attempt_history'][0]['outcome'], UPSTREAM_FID)
            self.assertEqual(h.called_steps()[2], 'step1')

    def test_a_blocker_wins_over_an_upstream_report(self):
        blocker = {'owner': 'step2', 'reason': 'Needs a decision', 'evidence': ['read the plan']}
        with tempfile.TemporaryDirectory() as tmp:
            h = chain(tmp, [{'write': ONE}, {'write': {'upstream.json': REPORT, 'blocked.json': blocker}}],
                      queue=[{'exit': 0}] * 2)
            state = h.run(limit=10)
            self.assertEqual(state['stop_reason'], 'blocked')
            self.assertEqual(state['steps']['step1']['status'], 'passed')
            self.assertTrue((h.root / 'blocked.json').is_file())
            self.assert_never_committed(h)

    def test_a_report_from_a_pass_that_broke_the_path_rules_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = chain(tmp, [{'write': ONE}, {'write': {'upstream.json': REPORT, 'stray.txt': 'x'}}],
                      queue=[{'exit': 0}] * 2)
            out = []
            state = h.run(limit=1, out=out.append)
            self.assertEqual(state['steps']['step1']['status'], 'passed')
            self.assertEqual(state['steps']['step2']['findings'][0]['check'], 'paths')
            self.assertIn('Ignored the upstream report from step step2: its pass broke the path rules', out)
            self.assert_never_committed(h)

    def test_a_second_report_in_a_row_to_the_same_step_stops_as_repeated(self):
        reworded = {**REPORT, 'reason': 'Still no spans on the plan IDs'}
        with tempfile.TemporaryDirectory() as tmp:
            h = chain(tmp, [
                {'write': ONE}, {'write': {'upstream.json': REPORT}},
                {'write': {'out/alpha/one.json': {'ok': True, 'n': 2}}}, {'write': {'upstream.json': reworded}},
            ], queue=[{'exit': 0}] * 2)
            state = h.run(limit=10)
            self.assertEqual((state['stop_reason'], state['passes']), (f'repeated {UPSTREAM_FID}', 4))
            self.assert_never_committed(h)


class ConcurrentUpstreamReportTests(ConcurrentCase):
    def test_a_report_on_a_shared_ancestor_supersedes_the_later_sibling(self):
        report = {'owner': 'roster', 'reason': 'Roster is missing a name', 'evidence': ['read roster.json']}
        h = self.harness(actions={
            'roster': [ROSTER, {'write': {'out/lantern/roster.json': {'ok': True, 'n': 2}}}],
            'step_a': [{'write': {'upstream.json': report}}, part('a')],
            'step_b': [part('b'), part('b')],
            'reviewer': [REVIEW],
        })
        state = h.run(max_workers=2, limit=10)
        self.assertEqual(state['stop_reason'], 'complete')
        fid = jochi.failure_id([{'owner': 'roster', 'check': 'upstream'}])
        self.assertEqual(self.outcomes(state, 'step_a')[0], (2, fid))
        self.assertEqual(self.outcomes(state, 'step_b')[0], (3, 'superseded'))
        self.assertEqual([p for p, _ in self.outcomes(state, 'roster')], [1, 4])
        self.assertEqual(h.git('log', '--all', '--format=%H', '--', 'upstream.json').strip(), '')
        self.assert_no_copies(h)


if __name__ == '__main__':
    unittest.main()
