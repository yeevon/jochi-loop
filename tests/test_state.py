"""Direct unit tests for jochi.state: persistence, scheduling, validation, and resume preparation."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from jochi import state as st
from jochi.checks import failure_id as failure_id_of
from jochi import workflow as wf
from tests.harness import RepoHarness, diamond_workflow

INVALID = f'Invalid state file {st.STATE}: '


def resolved_diamond(tmp, reverse_declared=False):
    h = RepoHarness(tmp, workflow=diamond_workflow(reverse_declared=reverse_declared))
    return wf.resolve_workflow(h.root, wf.load_workflow(h.root), {'topic': 'lantern'})


def run_state(resolved, **overrides):
    state = st.new_run_state(
        'run-001', 'workflow.json', {'topic': 'lantern'}, 'stdin_file', 'jochi/run-001', resolved['order']
    )
    state['passes'] = 1
    state['steps']['roster']['status'] = 'passed'
    state['step_id'] = 'step_a'
    state.update(overrides)
    return state


class PersistenceTests(unittest.TestCase):
    def test_new_run_state_has_the_documented_shape(self):
        state = st.new_run_state('run-002', 'wf.json', {'k': 'v'}, 'agent', 'jochi/run-002', ['a', 'b'])
        self.assertEqual(list(state), [
            'run_id', 'workflow', 'params', 'agent', 'branch', 'step_id',
            'steps', 'passes', 'stop_reason', 'finished',
        ])
        self.assertEqual(list(state['steps']), ['a', 'b'])
        self.assertEqual(state['steps']['a'], {
            'status': 'pending', 'findings': [], 'retrigger_findings': [],
            'attempt_history': [], 'last_failure': None, 'retrigger_failures': {}, 'failure_counts': {},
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
            self.assertEqual([p.name for p in (Path(tmp) / st.JOCHI_DIR).iterdir()], ['state.json'])

    def test_unreadable_state_raises_stop(self):
        for content in ('{nope', '{"a": 1, "a": 2}'):
            with self.subTest(content=content):
                with tempfile.TemporaryDirectory() as tmp:
                    (Path(tmp) / st.JOCHI_DIR).mkdir()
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

    def test_a_labeled_finding_validates(self):
        with tempfile.TemporaryDirectory() as tmp:
            resolved = resolved_diamond(tmp)
            state = run_state(resolved)
            state['steps']['step_a']['findings'] = [{'owner': 'step_a', 'label': 'lint', 'reason': 'r', 'check': 'c'}]
            self.assertIsNone(st.validate_steps_state(state, resolved))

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
            ('finding blank label', step('step_a', findings=[{'owner': 'step_a', 'label': '', 'reason': 'r'}]), None,
             INVALID + f"{sa}.findings[0] 'label' must be a non-empty string without whitespace"),
            ('finding spaced label', step('step_a', findings=[{'owner': 'step_a', 'label': 'a b', 'reason': 'r'}]), None,
             INVALID + f"{sa}.findings[0] 'label' must be a non-empty string without whitespace"),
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


class RefuseBlockedResumeTests(unittest.TestCase):
    def test_only_a_blocked_stop_with_a_blocker_file_present_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            previous = {'run_id': 'run-001', 'stop_reason': 'blocked'}
            self.assertIsNone(st.refuse_blocked_resume(tmp, previous))
            (Path(tmp) / 'blocked.json').write_text('{}', encoding='utf-8')
            self.assertIsNone(st.refuse_blocked_resume(tmp, {'run_id': 'run-001', 'stop_reason': 'limit'}))
            with self.assertRaises(wf.Stop) as caught:
                st.refuse_blocked_resume(tmp, previous)
            self.assertEqual(str(caught.exception), (
                'Run run-001 stopped on blocked.json; '
                'resolve the blocker and remove blocked.json before resuming'
            ))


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


def f(owner, check=None, reason='r'):
    item = {'owner': owner, 'reason': reason}
    if check is not None:
        item['check'] = check
    return item


class TransitionTests(unittest.TestCase):
    """apply_check_result on a diamond whose reviewer is the active step."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.resolved = resolved_diamond(tmp.name)
        self.state = run_state(self.resolved, step_id='reviewer')
        for sid in ('roster', 'step_a', 'step_b'):
            self.state['steps'][sid]['status'] = 'passed'

    def apply(self, guard=(), check=(), step_id='reviewer'):
        return st.apply_check_result(self.state, self.resolved, step_id, list(guard), list(check))

    def step(self, sid):
        return self.state['steps'][sid]

    def test_clean_pass_marks_step_passed_and_clears_ancestor_memory(self):
        self.step('reviewer').update(status='needs_retry', findings=[f('reviewer')], last_failure='x')
        self.step('reviewer')['retrigger_findings'] = [f('reviewer')]
        self.step('step_a')['retrigger_failures'] = {'reviewer': 'fid', 'other': 'keep'}
        self.assertEqual(self.apply(), ('pass', None, None))
        reviewer = self.step('reviewer')
        self.assertEqual(
            (reviewer['status'], reviewer['findings'], reviewer['retrigger_findings'], reviewer['last_failure']),
            ('passed', [], [], None),
        )
        self.assertEqual(self.step('step_a')['retrigger_failures'], {'other': 'keep'})
        self.assertIsNone(self.state['stop_reason'])

    def test_tainted_pass_keeps_only_self_findings_and_never_retriggers_upstream(self):
        guard = [{'owner': 'reviewer', 'check': 'paths', 'reason': 'stray'}]
        check = [f('step_a', 'c'), f('reviewer', 'self')]
        outcome, log_failure, notice = self.apply(guard, check)
        expected = failure_id_of(guard + [f('reviewer', 'self')])
        self.assertEqual((outcome, log_failure, notice), (expected, expected, None))
        self.assertEqual(self.step('reviewer')['findings'], guard + [f('reviewer', 'self')])
        self.assertEqual(self.step('reviewer')['status'], 'needs_retry')
        self.assertEqual(self.step('step_a')['status'], 'passed')
        self.assertEqual(self.step('step_a')['retrigger_findings'], [])
        self.assertIsNone(self.state['stop_reason'])
        self.assertEqual(self.step('reviewer')['last_failure'], expected)
        self.apply(guard, check)
        self.assertEqual(self.state['stop_reason'], 'repeated ' + expected)

    def test_invalid_owners_halt_with_a_check_contract_notice(self):
        outcome, log_failure, notice = self.apply(check=[f('step_a'), f('ghost'), f('roster'), f('ghost')])
        self.assertEqual(notice, (
            "Invalid finding owner(s) from step 'reviewer' check: 'ghost' "
            '(allowed step ids: reviewer, roster, step_a, step_b; any other owner must have no whitespace inside)'
        ))
        self.assertEqual((outcome, log_failure), ('check-contract', f'check-contract ({notice})'))
        self.assertEqual(self.state['stop_reason'], 'check contract')
        self.assertEqual(self.step('reviewer')['findings'], [{
            'owner': 'reviewer', 'check': 'check-contract', 'reason': notice,
        }])
        self.assertEqual(self.step('step_a')['status'], 'passed')

    def test_self_only_failure_records_findings_and_repeats_on_the_same_failure(self):
        self.step('step_a')['retrigger_failures'] = {'reviewer': 'old'}
        check = [f('reviewer', 'c1')]
        fid = failure_id_of(check)
        self.assertEqual(self.apply(check=check), (fid, fid, None))
        reviewer = self.step('reviewer')
        self.assertEqual((reviewer['status'], reviewer['findings'], reviewer['last_failure']), ('needs_retry', check, fid))
        self.assertEqual(self.step('step_a')['retrigger_failures'], {})
        self.assertIsNone(self.state['stop_reason'])
        self.apply(check=[f('reviewer', 'c1', reason='different text')])
        self.assertEqual(self.state['stop_reason'], 'repeated ' + fid)

    def test_upstream_findings_retrigger_that_step_and_reset_its_descendants(self):
        check = [f('step_a', 'peer')]
        fid = failure_id_of(check)
        self.step('reviewer')['last_failure'] = 'stale'
        self.assertEqual(self.apply(check=check), (fid, fid, None))
        step_a = self.step('step_a')
        self.assertEqual((step_a['status'], step_a['retrigger_findings'], step_a['findings']), ('needs_retry', check, []))
        self.assertEqual(step_a['retrigger_failures'], {'reviewer': fid})
        reviewer = self.step('reviewer')
        self.assertEqual((reviewer['status'], reviewer['findings'], reviewer['last_failure']), ('pending', [], None))
        self.assertEqual(self.step('step_b')['status'], 'passed')
        self.assertEqual(self.step('roster')['status'], 'passed')
        self.assertIsNone(self.state['stop_reason'])

    def test_upstream_plus_self_findings_keep_the_active_step_retrying_and_clear_stale_memory(self):
        # BUG-007: stale retrigger_failures on the active step are cleared when it is reset.
        self.step('reviewer')['retrigger_failures'] = {}
        self.step('step_a')['retrigger_failures'] = {}
        check = [f('step_a', 'peer'), f('reviewer', 'own')]
        self.apply(check=check)
        reviewer = self.step('reviewer')
        self.assertEqual((reviewer['status'], reviewer['findings']), ('needs_retry', [f('reviewer', 'own')]))
        self.assertEqual(reviewer['last_failure'], failure_id_of([f('reviewer', 'own')]))
        self.assertEqual(reviewer['retrigger_failures'], {})

    def test_multiple_upstream_owners_invalidate_the_union_of_their_descendants(self):
        self.step('step_b')['status'] = 'passed'
        self.apply(check=[f('roster', 'r'), f('step_b', 'b')])
        self.assertEqual(self.step('roster')['status'], 'needs_retry')
        self.assertEqual(self.step('step_b')['status'], 'needs_retry')
        self.assertEqual(self.step('step_a')['status'], 'pending')
        self.assertEqual(self.step('reviewer')['status'], 'pending')

    def test_repeated_upstream_failure_stops_and_wins_over_a_repeated_self_failure(self):
        up, own = [f('step_a', 'peer')], [f('reviewer', 'own')]
        up_fid, own_fid = failure_id_of(up), failure_id_of(own)
        self.step('step_a')['retrigger_failures'] = {'reviewer': up_fid}
        self.step('reviewer')['last_failure'] = own_fid
        self.apply(check=up + own)
        self.assertEqual(self.state['stop_reason'], 'repeated ' + up_fid)

    def test_repeated_self_failure_stops_when_the_upstream_failure_changed(self):
        own = [f('reviewer', 'own')]
        own_fid = failure_id_of(own)
        self.step('step_a')['retrigger_failures'] = {'reviewer': 'different'}
        self.step('reviewer')['last_failure'] = own_fid
        self.apply(check=[f('step_a', 'peer')] + own)
        self.assertEqual(self.state['stop_reason'], 'repeated ' + own_fid)
        self.assertEqual(self.step('step_a')['retrigger_failures'], {'reviewer': failure_id_of([f('step_a', 'peer')])})

    def test_upstream_owner_without_findings_has_its_memory_for_this_step_dropped(self):
        self.step('roster')['retrigger_failures'] = {'reviewer': 'old', 'step_a': 'keep'}
        self.apply(check=[f('step_a', 'peer')])
        self.assertEqual(self.step('roster')['retrigger_failures'], {'step_a': 'keep'})


if __name__ == '__main__':
    unittest.main()
