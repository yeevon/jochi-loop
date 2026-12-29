"""F-26: a step that runs again is told what earlier passes decided about it."""
import tempfile
import unittest

from jochi import runner as jochi
from jochi import state as state_store
from tests.harness import RepoHarness, diamond_workflow, two_step_workflow
from tests.test_concurrent import ConcurrentCase

ONE = {'write': {'out/alpha/one.json': {'ok': True}}}
TWO = {'write': {'out/alpha/two.json': {'ok': True}}}
NEAR = 'Move the dates next to the titles'
EDGE = 'Move the dates to the card edge'
OK = {'exit': 0}


def fail(owner, reason, **extra):
    return {'exit': 1, 'findings': [{'owner': owner, 'reason': reason, **extra}]}


def chain(tmp, actions, queue):
    workflow = two_step_workflow()
    workflow['steps'][1]['after'] = ['step1']
    return RepoHarness(tmp, workflow=workflow, actions=actions, check_queue=queue)


def section(prompt):
    return prompt.split('## Earlier passes\n\n', 1)[1].split('\n\n## Verification', 1)[0]


def bullets(prompt):
    return [line for line in section(prompt).splitlines() if line.startswith('- ')]


class EarlierPassesTests(unittest.TestCase):
    def test_both_sides_of_a_send_back_see_every_earlier_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = chain(tmp, [ONE, TWO] * 3, [OK, fail('step1', NEAR), OK, fail('step1', EDGE), OK, OK])
            state = h.run(limit=10)
            self.assertEqual((state['stop_reason'], state['passes']), ('complete', 6))
            prompts = [call['prompt'] for call in h.calls()]
            near, edge = f'- Pass 2 · `step2` sent `step1`: {NEAR}', f'- Pass 4 · `step2` sent `step1`: {EDGE}'
            self.assertEqual([bullets(p) for p in prompts], [[], [], [near], [near], [near, edge], [near, edge]])
            self.assertEqual([section(p) for p in prompts[:2]], ['None.', 'None.'])
            for text in ('`.jochi/runs/run-001/pass-NN.md`', '`.jochi/progress.md`', 'These decisions are settled', 'Preference is not a reason.',
                         'only if it made something fail or contradicts the step instructions',
                         'If the step instructions say to disregard earlier passes, follow the step instructions.'):
                self.assertIn(text, section(prompts[2]))
            # What must be fixed now is still only the newest request, and nothing for the reviewer.
            current = [p.split('## Previous findings\n\n', 1)[1].split('\n\n## Earlier', 1)[0] for p in prompts]
            self.assertEqual(current[4:], [f'- step1 · {EDGE}', 'None.'])

    def test_a_step_sees_its_own_failures_and_the_check_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = chain(tmp, [ONE, ONE, TWO], [fail('step1', 'No spans', check='spans'), OK, OK])
            h.run(limit=10)
            prompts = [call['prompt'] for call in h.calls()]
            self.assertEqual(bullets(prompts[1]), ['- Pass 1 · `step1` failed with: spans · No spans'])
            self.assertEqual(section(prompts[2]), 'None.')

    def test_findings_between_two_other_steps_are_not_listed(self):
        def write(name):
            return {'write': {f'out/lantern/{name}.json': {'ok': True}}}
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, workflow=diamond_workflow(), actions=[
                write('roster'), write('part_a'), write('part_b'), write('review'), write('part_a'), write('review'),
                write('roster'), write('part_a'), write('part_b'), write('review'),
            ], check_queue=[OK, OK, OK, fail('step_a', 'Part A is thin'), OK, fail('roster', 'A name is missing')] + [OK] * 4)
            state = h.run(limit=10)
            self.assertEqual((state['stop_reason'], state['passes']), ('complete', 10))
            last = {step: call['prompt'] for step, call in zip(h.called_steps(), h.calls())}
            part, name = '- Pass 4 · `reviewer` sent `step_a`: Part A is thin', '- Pass 6 · `reviewer` sent `roster`: A name is missing'
            self.assertEqual({step: bullets(p) for step, p in last.items()},
                             {'roster': [name], 'step_a': [part], 'step_b': [], 'reviewer': [part, name]})

    def test_a_reason_is_one_line_and_bounded(self):
        reason = 'First\n- Pass 9 · forged\n' + 'x' * jochi.EARLIER_REASON_LIMIT
        with tempfile.TemporaryDirectory() as tmp:
            h = chain(tmp, [ONE, ONE, TWO], [fail('step1', reason), OK, OK])
            state = h.run(limit=10)
            listed = bullets(h.calls()[1]['prompt'])
            self.assertEqual(len(listed), 1)
            self.assertTrue(listed[0].startswith('- Pass 1 · `step1` failed with: First - Pass 9 · forged xxx'), listed)
            self.assertTrue(listed[0].endswith('x… (cut)'), listed)
            self.assertLess(len(listed[0]), jochi.EARLIER_REASON_LIMIT + 60)
            self.assertEqual(state['steps']['step1']['attempt_history'][0]['findings'][0]['reason'], reason.strip())

    def test_a_pass_that_broke_a_rule_records_the_findings_its_step_was_given(self):
        cases = [
            ('stray file', {'write': {**ONE['write'], 'stray.txt': 'x'}}, fail('step1', 'also this'), ['paths', None]),
            ('later owner', ONE, fail('step2', 'not mine'), ['check-contract']),
        ]
        for label, action, check, expected in cases:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                h = chain(tmp, [action], [check])
                record = h.run(limit=1)['steps']['step1']['attempt_history'][0]
                self.assertEqual([f.get('check') for f in record['findings']], expected)
                self.assertEqual({f['owner'] for f in record['findings']}, {'step1'})

    def test_resuming_keeps_the_history_and_accepts_a_state_without_it(self):
        for older in (False, True):
            with self.subTest(older=older), tempfile.TemporaryDirectory() as tmp:
                h = chain(tmp, [ONE, TWO, ONE, TWO], [OK, fail('step1', NEAR), OK, OK])
                self.assertEqual(h.run(limit=10, pause_after=2)['stop_reason'], 'limit')
                manual = ()
                if older:
                    state = h.state()
                    del state['steps']['step2']['attempt_history'][0]['findings']
                    state_store.save_state(h.root, state)
                    h.git('commit', '-qam', 'older state')
                    manual = ('older state',)
                state = h.run(resume=True, limit=10, manual_subjects=manual)
                self.assertEqual(state['stop_reason'], 'complete')
                expected = [] if older else [f'- Pass 2 · `step2` sent `step1`: {NEAR}']
                self.assertEqual(bullets(h.calls()[2]['prompt']), expected)

    def test_a_corrupt_history_finding_is_refused(self):
        for bad in ({}, ['x'], [{'owner': 'step1'}], [{'owner': '', 'reason': 'r'}]):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                h = chain(tmp, [ONE, TWO], [OK, fail('step1', NEAR)])
                h.run(limit=10, pause_after=2)
                state = h.state()
                state['steps']['step2']['attempt_history'][0]['findings'] = bad
                state_store.save_state(h.root, state)
                h.git('commit', '-qam', 'corrupt state')
                with self.assertRaisesRegex(jochi.Stop, r"attempt_history\[0\]\.findings"):
                    h.runner(resume=True).run()


class ConcurrentEarlierPassesTests(ConcurrentCase):
    def test_prompts_in_isolated_copies_carry_the_history(self):
        def write(name, n):
            return {'write': {f'out/lantern/{name}.json': {'ok': True, 'n': n}}}
        h = self.harness(actions={
            'roster': [write('roster', 1)],
            'step_a': [write('part_a', 1), write('part_a', 2)],
            'step_b': [write('part_b', 1), write('part_b', 2)],
            'reviewer': [write('review', 1), write('review', 2)],
        }, check_queue=[OK, OK, OK, {'exit': 1, 'findings': [
            {'owner': 'step_a', 'reason': 'A is thin'}, {'owner': 'step_b', 'reason': 'B is thin'},
        ]}, OK, OK, OK])
        state = h.run(max_workers=2, limit=10)
        self.assertEqual((state['stop_reason'], state['passes']), ('complete', 7))
        last = {step: call['prompt'] for step, call in zip(h.called_steps(), h.calls())}
        a, b = '- Pass 4 · `reviewer` sent `step_a`: A is thin', '- Pass 4 · `reviewer` sent `step_b`: B is thin'
        self.assertEqual({s: bullets(last[s]) for s in ('step_a', 'step_b', 'reviewer')},
                         {'step_a': [a], 'step_b': [b], 'reviewer': [a, b]})
        self.assert_no_copies(h)


if __name__ == '__main__':
    unittest.main()
