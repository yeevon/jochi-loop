"""Direct unit tests for ralph.state: persistence, scheduling, validation, and resume preparation."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from ralph import state as st
from ralph import workflow as wf
from tests.harness import RepoHarness, diamond_workflow

INVALID = f'Invalid state file {st.STATE}: '


def resolved_diamond(tmp, reverse_declared=False):
    h = RepoHarness(tmp, workflow=diamond_workflow(reverse_declared=reverse_declared))
    return wf.resolve_workflow(h.root, wf.load_workflow(h.root), {'topic': 'lantern'})


def run_state(resolved, **overrides):
    state = st.new_run_state(
        'run-001', 'workflow.json', {'topic': 'lantern'}, 'stdin_file', 'ralph/run-001', resolved['order']
    )
    state['passes'] = 1
    state['steps']['roster']['status'] = 'passed'
    state['step_id'] = 'step_a'
    state.update(overrides)
    return state


class PersistenceTests(unittest.TestCase):
    def test_new_run_state_has_the_documented_shape(self):
        state = st.new_run_state('run-002', 'wf.json', {'k': 'v'}, 'agent', 'ralph/run-002', ['a', 'b'])
        self.assertEqual(list(state), [
            'run_id', 'workflow', 'params', 'agent', 'branch', 'step_id',
            'steps', 'passes', 'stop_reason', 'finished',
        ])
        self.assertEqual(list(state['steps']), ['a', 'b'])
        self.assertEqual(state['steps']['a'], {
            'status': 'pending', 'findings': [], 'retrigger_findings': [],
            'attempt_history': [], 'last_failure': None, 'retrigger_failures': {},
        })
        self.assertEqual((state['passes'], state['stop_reason'], state['finished']), (0, None, False))
        self.assertIsNot(state['steps']['a'], state['steps']['b'])

    def test_save_load_round_trip_formats_json_and_leaves_no_temp_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(st.load_state(tmp))
            state = {'run_id': 'run-001', 'steps': {}}
            st.save_state(tmp, state)
            st.save_state(tmp, dict(state, passes=2))
            self.assertEqual(st.load_state(tmp), dict(state, passes=2))
            text = (Path(tmp) / st.STATE).read_text(encoding='utf-8')
            self.assertEqual(text, json.dumps(dict(state, passes=2), indent=2) + '\n')
            self.assertEqual([p.name for p in (Path(tmp) / st.RALPH_DIR).iterdir()], ['state.json'])

    def test_unreadable_state_raises_stop(self):
        for content in ('{nope', '{"a": 1, "a": 2}'):
            with self.subTest(content=content):
                with tempfile.TemporaryDirectory() as tmp:
                    (Path(tmp) / st.RALPH_DIR).mkdir()
                    (Path(tmp) / st.STATE).write_text(content, encoding='utf-8')
                    with self.assertRaisesRegex(wf.Stop, rf'^Unreadable state file {st.STATE}: '):
                        st.load_state(tmp)


class SchedulingTests(unittest.TestCase):
    def test_ready_steps_follow_topological_order_for_both_declaration_orders(self):
        for reverse in (False, True):
            with self.subTest(reverse_declared=reverse):
                with tempfile.TemporaryDirectory() as tmp:
                    resolved = resolved_diamond(tmp, reverse)
                    state = st.new_run_state('r', 'w', {}, 'a', 'b', resolved['order'])
                    self.assertEqual(st.ready_steps(state, resolved), ['roster'])
                    state['steps']['roster']['status'] = 'passed'
                    # Ties break by declaration order.
                    first, second = ('step_b', 'step_a') if reverse else ('step_a', 'step_b')
                    self.assertEqual(st.ready_steps(state, resolved), [first, second])
                    self.assertEqual(st.next_ready_step(state, resolved), first)
                    state['steps'][first]['status'] = 'passed'
                    self.assertEqual(st.ready_steps(state, resolved), [second])
                    state['steps'][second]['status'] = 'needs_retry'
                    self.assertEqual(st.ready_steps(state, resolved), [second])
                    state['steps'][second]['status'] = 'passed'
                    self.assertEqual(st.ready_steps(state, resolved), ['reviewer'])
                    state['steps']['reviewer']['status'] = 'passed'
                    self.assertEqual(st.ready_steps(state, resolved), [])
                    self.assertIsNone(st.next_ready_step(state, resolved))


class ValidationTests(unittest.TestCase):
    def test_a_consistent_state_validates(self):
        with tempfile.TemporaryDirectory() as tmp:
            resolved = resolved_diamond(tmp)
            self.assertIsNone(st.validate_steps_state(run_state(resolved), resolved))

    def test_validation_errors_use_exact_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            resolved = resolved_diamond(tmp)
        record = {'pass': 1, 'agent': 'a', 'exit_code': 0, 'outcome': 'pass'}
        sa = "steps['step_a']"

        def step(sid, **changes):
            return lambda state: state['steps'][sid].update(changes)

        def top(**changes):
            return lambda state: state.update(changes)

        def all_passed(state):
            for entry in state['steps'].values():
                entry['status'] = 'passed'

        cases = [
            ('root not object', lambda s: None, [], INVALID + 'root must be a JSON object'),
            ('passes negative', top(passes=-1), None, INVALID + "'passes' must be a non-negative integer"),
            ('passes bool', top(passes=True), None, INVALID + "'passes' must be a non-negative integer"),
            ('passes str', top(passes='1'), None, INVALID + "'passes' must be a non-negative integer"),
            ('blank run_id', top(run_id=' '), None, INVALID + "'run_id' must be a non-empty string"),
            ('blank branch', top(branch=''), None, INVALID + "'branch' must be a non-empty string"),
            ('steps missing', lambda s: s.pop('steps'), None, INVALID + "missing or malformed 'steps' mapping"),
            ('steps mismatch', lambda s: s['steps'].pop('reviewer'), None,
             INVALID + "'steps' mismatch with workflow (missing reviewer)"),
            ('steps unknown', lambda s: s['steps'].update(extra={}), None,
             INVALID + "'steps' mismatch with workflow (unknown extra)"),
            ('step not object', lambda s: s['steps'].update(step_a='x'), None,
             INVALID + "step 'step_a' state must be an object"),
            ('bad status', step('step_a', status='bogus'), None,
             INVALID + "step 'step_a' has invalid status 'bogus'"),
            ('findings not list', step('step_a', findings='x'), None, INVALID + f'{sa}.findings must be a list'),
            ('finding not object', step('step_a', findings=[1]), None,
             INVALID + f'{sa}.findings[0] must be an object'),
            ('finding no owner', step('step_a', findings=[{'reason': 'r'}]), None,
             INVALID + f"{sa}.findings[0] missing non-empty 'owner'"),
            ('finding wrong owner', step('step_a', findings=[{'owner': 'x', 'reason': 'r'}]), None,
             INVALID + f"{sa}.findings[0] owner 'x' does not match step 'step_a'"),
            ('finding no reason', step('step_a', findings=[{'owner': 'step_a'}]), None,
             INVALID + f"{sa}.findings[0] missing non-empty 'reason'"),
            ('finding blank check', step('step_a', findings=[{'owner': 'step_a', 'reason': 'r', 'check': ' '}]), None,
             INVALID + f"{sa}.findings[0] 'check' must be a non-empty string"),
            ('retrigger_findings not list', step('step_a', retrigger_findings={}), None,
             INVALID + f'{sa}.retrigger_findings must be a list'),
            ('history not list', step('step_a', attempt_history={}), None,
             INVALID + f'{sa}.attempt_history must be a list'),
            ('history item not object', step('step_a', attempt_history=['x']), None,
             INVALID + f'{sa}.attempt_history[0] must be an object'),
            ('history bad pass', step('step_a', attempt_history=[dict(record, **{'pass': 0})]), None,
             INVALID + f'{sa}.attempt_history[0].pass must be an int >= 1'),
            ('history bad agent', step('step_a', attempt_history=[dict(record, agent='')]), None,
             INVALID + f'{sa}.attempt_history[0].agent must be non-empty'),
            ('history bad exit_code', step('step_a', attempt_history=[dict(record, exit_code='0')]), None,
             INVALID + f'{sa}.attempt_history[0].exit_code must be an int'),
            ('history bad outcome', step('step_a', attempt_history=[dict(record, outcome='')]), None,
             INVALID + f'{sa}.attempt_history[0].outcome must be non-empty'),
            ('missing last_failure', lambda s: s['steps']['step_a'].pop('last_failure'), None,
             INVALID + f"{sa} missing 'last_failure'"),
            ('blank last_failure', step('step_a', last_failure=' '), None,
             INVALID + f'{sa}.last_failure must be null or non-empty string'),
            ('retrigger_failures not object', step('step_a', retrigger_failures=[]), None,
             INVALID + f'{sa}.retrigger_failures must be an object'),
            ('retrigger key not descendant', step('step_a', retrigger_failures={'step_b': 'abc'}), None,
             INVALID + f"{sa}.retrigger_failures key 'step_b' is not a downstream dependent of 'step_a'"),
            ('blank retrigger fid', step('roster', retrigger_failures={'step_a': ' '}), None,
             INVALID + "steps['roster'].retrigger_failures['step_a'] must be a non-empty string"),
            ('passed with pending dependency',
             lambda s: (s['steps']['roster'].update(status='pending'), s['steps']['step_a'].update(status='passed')),
             None, f"Inconsistent DAG state in {st.STATE}: passed step 'step_a' depends on non-passed step 'roster' (pending)"),
            ('passed with findings', step('roster', findings=[{'owner': 'roster', 'reason': 'r'}]), None,
             f"Inconsistent DAG state in {st.STATE}: passed step 'roster' cannot have active findings"),
            ('all passed', all_passed, None,
             f'Inconsistent DAG state in {st.STATE}: all steps are passed on an unfinished run'),
            ('step_id not ready', top(step_id='reviewer'), None,
             f"Invalid or non-ready step_id 'reviewer' in {st.STATE}"),
            ('step_id not a string', top(step_id=5), None, f'Invalid or non-ready step_id 5 in {st.STATE}'),
        ]
        for label, mutate, replacement, message in cases:
            with self.subTest(label):
                state = run_state(resolved)
                if replacement is not None:
                    state = replacement
                else:
                    mutate(state)
                with self.assertRaises(wf.Stop) as caught:
                    st.validate_steps_state(state, resolved)
                self.assertEqual(str(caught.exception), message)


class ResumePreparationTests(unittest.TestCase):
    def test_repeated_stop_clears_failure_memory_and_other_stops_keep_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            resolved = resolved_diamond(tmp, reverse_declared=True)
        for stop_reason, keeps_memory in (('repeated abc123', False), ('limit', True), ('blocked', True)):
            with self.subTest(stop_reason=stop_reason):
                state = run_state(resolved, stop_reason=stop_reason, finished=True)
                state['steps']['step_a']['last_failure'] = 'fid'
                state['steps']['roster']['retrigger_failures'] = {'step_a': 'fid'}
                prepared = st.prepare_resume_state(copy.deepcopy(state), resolved, 'other_agent')
                self.assertEqual(prepared['steps']['step_a']['last_failure'], 'fid' if keeps_memory else None)
                self.assertEqual(
                    prepared['steps']['roster']['retrigger_failures'],
                    {'step_a': 'fid'} if keeps_memory else {},
                )
                self.assertIsNone(prepared['stop_reason'])
                self.assertIs(prepared['finished'], False)
                self.assertEqual(prepared['agent'], 'other_agent')

    def test_steps_are_reordered_topologically(self):
        with tempfile.TemporaryDirectory() as tmp:
            resolved = resolved_diamond(tmp, reverse_declared=True)
        state = run_state(resolved)
        state['steps'] = dict(reversed(list(state['steps'].items())))
        prepared = st.prepare_resume_state(state, resolved, 'a')
        self.assertEqual(list(prepared['steps']), resolved['order'])


if __name__ == '__main__':
    unittest.main()
