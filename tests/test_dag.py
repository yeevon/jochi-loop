"""Standalone DAG scheduling, cross-step retriggering, repeated-failure, resume, and dry-run tests (Feature 03)."""
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from ralph import runner as ralph
from tests.test_runner import CHECK_SCRIPT, REPO_ROOT, STUB, TOOLS_RALPH


def diamond_workflow(*, reverse_declared=False):
    roster = {
        'id': 'roster',
        'prompt': 'prompts/roster.md',
        'writes': ['out/{topic}/roster.json'],
        'check': f'{sys.executable} checks/verify.py roster out/{{topic}}/roster.json',
    }
    step_a = {
        'id': 'step_a',
        'after': ['roster'],
        'prompt': 'prompts/step_a.md',
        'writes': ['out/{topic}/part_a.json'],
        'check': f'{sys.executable} checks/verify.py step_a out/{{topic}}/part_a.json',
    }
    step_b = {
        'id': 'step_b',
        'after': ['roster'],
        'prompt': 'prompts/step_b.md',
        'writes': ['out/{topic}/part_b.json'],
        'check': f'{sys.executable} checks/verify.py step_b out/{{topic}}/part_b.json',
    }
    reviewer = {
        'id': 'reviewer',
        'after': ['step_a', 'step_b'],
        'prompt': 'prompts/reviewer.md',
        'writes': ['out/{topic}/review.json'],
        'check': f'{sys.executable} checks/verify.py reviewer out/{{topic}}/review.json',
    }
    steps = (
        [reviewer, step_b, roster, step_a]
        if reverse_declared
        else [roster, step_a, step_b, reviewer]
    )
    return {
        'parameters': ['topic'],
        'protected': ['checks/**', 'prompts/**', 'workflow.json', 'agents.json'],
        'steps': steps,
    }


class DagHarness:
    """Disposable target git repository with a 4-step diamond DAG workflow and stub agents."""

    def __init__(self, tmp, *, actions=(), check_queue=None, workflow=None, reverse_declared=False):
        self.tmp = Path(tmp)
        self.root = self.tmp / 'diamond-repo'
        self.bin = self.tmp / 'bin'
        self.log = self.tmp / 'calls.jsonl'
        self.actions_file = self.tmp / 'actions.json'
        self.queue_file = self.tmp / 'check_queue.json'

        (self.root / 'prompts').mkdir(parents=True)
        (self.root / 'checks').mkdir(parents=True)
        for sid, target in (
            ('roster', 'roster.json'),
            ('step_a', 'part_a.json'),
            ('step_b', 'part_b.json'),
            ('reviewer', 'review.json'),
        ):
            (self.root / f'prompts/{sid}.md').write_text(
                f'Complete {sid}: write out/{{topic}}/{target} with ok=true.\n',
                encoding='utf-8',
            )
        (self.root / 'checks/verify.py').write_text(CHECK_SCRIPT, encoding='utf-8')

        wf_data = workflow or diamond_workflow(reverse_declared=reverse_declared)
        (self.root / 'workflow.json').write_text(json.dumps(wf_data, indent=2), encoding='utf-8')

        agents = {
            'agents': {
                'stdin_file': {
                    'command': ['stub-agent', '--name', 'stdin_file', '-C', '{workdir}', '-o', '{message_file}'],
                },
                'stdin_stdout': {
                    'command': ['stub-agent', '--name', 'stdin_stdout', '--stdout'],
                    'cwd': '{workdir}',
                },
                'arg_stdout': {
                    'command': ['stub-agent', '--name', 'arg_stdout', '--prompt-arg', '{prompt}', '--stdout'],
                    'cwd': '{workdir}',
                },
                'file_stdout': {
                    'command': ['stub-agent', '--name', 'file_stdout', '--prompt-file', '{prompt_file}', '--stdout'],
                    'cwd': '{workdir}',
                },
            },
            'default_agent': 'stdin_file',
        }
        (self.root / 'agents.json').write_text(json.dumps(agents, indent=2), encoding='utf-8')

        self.bin.mkdir()
        stub = self.bin / 'stub-agent'
        stub.write_text(STUB.format(python=sys.executable), encoding='utf-8')
        stub.chmod(0o755)

        self.git('init', '-q')
        self.git('config', 'user.name', 'test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'initial')
        self.base_sha = self.git('rev-parse', 'HEAD').strip()

        self.script(actions)
        if check_queue is not None:
            self.set_checks(check_queue)

    def git(self, *args):
        return subprocess.run(
            ['git', '-C', str(self.root), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def script(self, actions):
        self.actions_file.write_text(json.dumps(list(actions)), encoding='utf-8')

    def set_checks(self, queue):
        self.queue_file.write_text(json.dumps(list(queue)), encoding='utf-8')

    def calls(self):
        if not self.log.is_file():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding='utf-8').splitlines()]

    def called_steps(self):
        out = []
        for call in self.calls():
            first_line = call['prompt'].splitlines()[0]
            # "# Ralph pass · Step <step_id>"
            out.append(first_line.split('Step ', 1)[1].strip())
        return out

    def env(self):
        env = {
            'STUB_LOG': str(self.log),
            'STUB_ACTIONS': str(self.actions_file),
            'PATH': f"{self.bin}:{os.environ.get('PATH', '')}",
        }
        if self.queue_file.is_file():
            env['CHECK_QUEUE'] = str(self.queue_file)
        return env

    def runner(self, **options):
        if not options.get('resume') and 'params' not in options:
            options['params'] = ['topic=lantern']
        options.setdefault('out', lambda _: None)
        return ralph.Runner(self.root, **options)

    def assert_runner_commits(self, testcase, state=None, *, base=None, expected_passes=None):
        st = state or self.state()
        ref_base = base or self.base_sha
        count = st['passes'] if expected_passes is None else expected_passes
        subjects = [
            line for line in self.git('log', '--format=%s', f"{ref_base}..{st['branch']}").splitlines()
            if line
        ]
        testcase.assertEqual(
            len(subjects),
            count,
            f"Expected {count} runner commits on {st['branch']}, found {len(subjects)}: {subjects}",
        )
        prefix = f"ralph {st['run_id']} "
        for subject in subjects:
            testcase.assertTrue(
                subject.startswith(prefix),
                f"Non-runner commit detected on {st['branch']}: {subject!r}",
            )
        return subjects

    def run(self, testcase=None, *, audit_full_branch=True, **options):
        resume = bool(options.get('resume'))
        prev_passes = self.state()['passes'] if (resume and (self.root / '.ralph/state.json').is_file()) else 0
        pre_head = self.git('rev-parse', 'HEAD').strip()
        with patch.dict(os.environ, self.env()):
            state = self.runner(**options).run()
        if testcase is not None:
            if audit_full_branch:
                self.assert_runner_commits(testcase, state)
            else:
                self.assert_runner_commits(
                    testcase,
                    state,
                    base=pre_head,
                    expected_passes=state['passes'] - prev_passes,
                )
        return state

    def dry_run(self, **options):
        with patch.dict(os.environ, self.env()):
            return self.runner(**options).dry_run()

    def state(self):
        return json.loads((self.root / '.ralph/state.json').read_text(encoding='utf-8'))


class DagSchedulingAndStateTests(unittest.TestCase):
    def test_reverse_declared_diamond_schedules_in_topological_order_and_persists_attempt_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                reverse_declared=True,
                actions=[
                    {'write': {'out/lantern/roster.json': {'ok': True}}},
                    {'write': {'out/lantern/part_b.json': {'ok': True}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},
                    {'write': {'out/lantern/review.json': {'ok': True}}},
                ],
            )
            with patch.dict(os.environ, h.env()):
                r = h.runner(limit=10)
                r.start()
                self.assertEqual(r.ready_steps(), ['roster'])
                self.assertEqual(r.next_ready_step(), 'roster')

                r.one_pass()
                # step_b was declared earlier than step_a in reverse_declared workflow.json
                self.assertEqual(r.ready_steps(), ['step_b', 'step_a'])
                self.assertEqual(r.next_ready_step(), 'step_b')

                r.one_pass()
                self.assertEqual(r.ready_steps(), ['step_a'])
                self.assertEqual(r.next_ready_step(), 'step_a')

                r.one_pass()
                self.assertEqual(r.ready_steps(), ['reviewer'])
                self.assertEqual(r.next_ready_step(), 'reviewer')

                r.one_pass()
                self.assertEqual(r.ready_steps(), [])
                self.assertIsNone(r.next_ready_step())

            state = h.state()
            h.assert_runner_commits(self, state)
            self.assertEqual(state['stop_reason'], 'complete')
            self.assertTrue(state['finished'])
            self.assertIsNone(state['step_id'])
            self.assertEqual(list(state['steps'].keys()), ['roster', 'step_b', 'step_a', 'reviewer'])
            self.assertEqual(h.called_steps(), ['roster', 'step_b', 'step_a', 'reviewer'])
            for expected_pass, sid in enumerate(['roster', 'step_b', 'step_a', 'reviewer'], start=1):
                entry = state['steps'][sid]
                self.assertEqual(entry['status'], 'passed')
                self.assertEqual(entry['findings'], [])
                self.assertEqual(entry['retrigger_findings'], [])
                self.assertIsNone(entry['last_failure'])
                self.assertEqual(entry['retrigger_failures'], {})
                self.assertEqual(entry['attempt_history'], [{
                    'pass': expected_pass,
                    'agent': 'stdin_file',
                    'exit_code': 0,
                    'outcome': 'pass',
                }])


class CrossStepRetriggerTests(unittest.TestCase):
    def test_selective_retrigger_reruns_only_blamed_specialist_and_reviewer_never_sibling(self):
        retrigger_finding = {
            'owner': 'step_a',
            'check': 'peer_tag',
            'reason': 'Set peer_tag to "lantern-sync" in part_a.json',
        }
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                actions=[
                    {'write': {'out/lantern/roster.json': {'ok': True}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True, 'v': 1}}},
                    {'write': {'out/lantern/part_b.json': {'ok': True, 'peer_tag': 'lantern-sync'}}},
                    {'write': {'out/lantern/review.json': {'ok': False}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True, 'peer_tag': 'lantern-sync'}}},
                    {'write': {'out/lantern/review.json': {'ok': True}}},
                ],
                check_queue=[
                    {'exit': 0},
                    {'exit': 0},
                    {'exit': 0},
                    {'exit': 1, 'findings': [retrigger_finding]},
                    {'exit': 0},
                    {'exit': 0},
                ],
            )
            state = h.run(self, limit=10)
            self.assertEqual(state['stop_reason'], 'complete')
            self.assertEqual(state['passes'], 6)
            self.assertEqual(
                h.called_steps(),
                ['roster', 'step_a', 'step_b', 'reviewer', 'step_a', 'reviewer'],
            )
            self.assertEqual(len(state['steps']['step_b']['attempt_history']), 1)
            self.assertEqual(len(state['steps']['roster']['attempt_history']), 1)
            self.assertEqual(len(state['steps']['step_a']['attempt_history']), 2)
            self.assertEqual(len(state['steps']['reviewer']['attempt_history']), 2)
            self.assertEqual(state['steps']['step_a']['retrigger_failures'], {})

            step_a_retry_prompt = h.calls()[4]['prompt']
            self.assertIn('step_a · peer_tag · Set peer_tag to "lantern-sync" in part_a.json', step_a_retry_prompt)
            self.assertNotIn('step_b ·', step_a_retry_prompt)
            self.assertNotIn('reviewer ·', step_a_retry_prompt)

    def test_intermediate_self_check_and_paths_failure_preserves_retrigger_findings(self):
        r1 = {'owner': 'step_a', 'check': 'peer_tag', 'reason': 'Missing peer_tag sync-9'}
        c1 = {'owner': 'step_a', 'check': 'schema', 'reason': 'Missing summary field'}
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                actions=[
                    {'write': {'out/lantern/roster.json': {'ok': True}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},
                    {'write': {'out/lantern/part_b.json': {'ok': True}}},
                    {'write': {'out/lantern/review.json': {'ok': False}}},
                    # Pass 5: step_a fails its own check with C1
                    {'write': {'out/lantern/part_a.json': {'ok': False}}},
                    # Pass 6: step_a also triggers a stray paths violation while passing check
                    {'write': {'out/lantern/part_a.json': {'ok': True}, 'stray.txt': 'oops'}},
                    # Pass 7: step_a fixes cleanly
                    {'write': {'out/lantern/part_a.json': {'ok': True, 'peer_tag': 'sync-9'}}},
                    # Pass 8: reviewer approves
                    {'write': {'out/lantern/review.json': {'ok': True}}},
                ],
                check_queue=[
                    {'exit': 0},
                    {'exit': 0},
                    {'exit': 0},
                    {'exit': 1, 'findings': [r1]},
                    {'exit': 1, 'findings': [c1]},
                    {'exit': 0},
                    {'exit': 0},
                    {'exit': 0},
                ],
            )
            with patch.dict(os.environ, h.env()):
                r = h.runner(limit=10)
                r.start()
                for _ in range(5):
                    r.one_pass()
                snap5 = h.state()
                # Self last_failure hashes only [C1], excluding carried-over [R1].
                self.assertEqual(snap5['steps']['step_a']['last_failure'], ralph.failure_id([c1]))
                self.assertEqual(snap5['steps']['step_a']['retrigger_findings'], [r1])
                self.assertEqual(snap5['steps']['step_a']['findings'], [c1])

                r.one_pass()  # Pass 6: stray path violation
                snap6 = h.state()
                self.assertEqual(snap6['steps']['step_a']['retrigger_findings'], [r1])
                self.assertEqual(snap6['steps']['step_a']['findings'][0]['check'], 'paths')

                r.one_pass()  # Pass 7: step_a passes
                r.one_pass()  # Pass 8: reviewer passes

            final = h.state()
            h.assert_runner_commits(self, final)
            self.assertEqual(final['stop_reason'], 'complete')
            self.assertEqual(final['passes'], 8)
            prompt_after_c1 = h.calls()[5]['prompt']
            self.assertIn('step_a · peer_tag · Missing peer_tag sync-9', prompt_after_c1)
            self.assertIn('step_a · schema · Missing summary field', prompt_after_c1)
            prompt_after_paths = h.calls()[6]['prompt']
            self.assertIn('step_a · peer_tag · Missing peer_tag sync-9', prompt_after_paths)
            self.assertIn('Wrote outside writable paths: stray.txt', prompt_after_paths)

    def test_multi_owner_retrigger_and_partial_approval_clears_approved_owner_memory(self):
        fa = {'owner': 'step_a', 'check': 'tag-a', 'reason': 'Fix tag A'}
        fb1 = {'owner': 'step_b', 'check': 'tag-b-1', 'reason': 'Fix tag B1'}
        fb2 = {'owner': 'step_b', 'check': 'tag-b-2', 'reason': 'Fix tag B2'}
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                actions=[
                    {'write': {'out/lantern/roster.json': {'ok': True}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},
                    {'write': {'out/lantern/part_b.json': {'ok': True}}},
                    {'write': {'out/lantern/review.json': {'ok': False}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True, 'fixed': True}}},
                    {'write': {'out/lantern/part_b.json': {'ok': True, 'attempt': 1}}},
                    {'write': {'out/lantern/review.json': {'ok': False}}},
                    {'write': {'out/lantern/part_b.json': {'ok': True, 'attempt': 2}}},
                    {'write': {'out/lantern/review.json': {'ok': True}}},
                ],
                check_queue=[
                    {'exit': 0},
                    {'exit': 0},
                    {'exit': 0},
                    # Pass 4: reviewer blames both step_a and step_b
                    {'exit': 1, 'findings': [fa, fb1]},
                    # Pass 5: step_a passes
                    {'exit': 0},
                    # Pass 6: step_b passes its own check
                    {'exit': 0},
                    # Pass 7: reviewer approves step_a (0 findings) and emits distinct finding fb2 for step_b
                    {'exit': 1, 'findings': [fb2]},
                    # Pass 8: step_b fixes fb2
                    {'exit': 0},
                    # Pass 9: reviewer approves all
                    {'exit': 0},
                ],
            )
            with patch.dict(os.environ, h.env()):
                r = h.runner(limit=12)
                r.start()
                for _ in range(4):
                    r.one_pass()
                # Both step_a and step_b are ready; reviewer is pending and not ready.
                self.assertEqual(r.ready_steps(), ['step_a', 'step_b'])
                self.assertEqual(h.state()['steps']['reviewer']['status'], 'pending')
                self.assertIn('reviewer', h.state()['steps']['step_a']['retrigger_failures'])
                self.assertIn('reviewer', h.state()['steps']['step_b']['retrigger_failures'])

                for _ in range(3):  # Passes 5, 6, 7
                    r.one_pass()
                snap7 = h.state()
                # step_a received zero findings on pass 7 -> retrigger_failures cleared and step_a stays passed!
                self.assertEqual(snap7['steps']['step_a']['status'], 'passed')
                self.assertEqual(snap7['steps']['step_a']['retrigger_failures'], {})
                self.assertEqual(snap7['steps']['step_b']['status'], 'needs_retry')
                self.assertEqual(
                    snap7['steps']['step_b']['retrigger_failures']['reviewer'],
                    ralph.failure_id([fb2]),
                )

                r.one_pass()  # Pass 8: step_b
                r.one_pass()  # Pass 9: reviewer

            final = h.state()
            h.assert_runner_commits(self, final)
            self.assertEqual(final['stop_reason'], 'complete')
            self.assertEqual(
                h.called_steps(),
                ['roster', 'step_a', 'step_b', 'reviewer', 'step_a', 'step_b', 'reviewer', 'step_b', 'reviewer'],
            )
            # Scoped prompts on pass 5 (step_a) and pass 6 (step_b)
            self.assertIn('Fix tag A', h.calls()[4]['prompt'])
            self.assertNotIn('Fix tag B1', h.calls()[4]['prompt'])
            self.assertIn('Fix tag B1', h.calls()[5]['prompt'])
            self.assertNotIn('Fix tag A', h.calls()[5]['prompt'])

    def test_transitive_root_retrigger_resets_all_dependents_and_clears_last_failure(self):
        rev_self = {'owner': 'reviewer', 'check': 'rev-schema', 'reason': 'Bad review format'}
        root_blame = {'owner': 'roster', 'check': 'missing-aspect', 'reason': 'Aspect list incomplete'}
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                actions=[
                    {'write': {'out/lantern/roster.json': {'ok': True}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},
                    {'write': {'out/lantern/part_b.json': {'ok': True}}},
                    {'write': {'out/lantern/review.json': {'ok': True}}},
                ],
                check_queue=[
                    {'exit': 0},  # pass 1: roster
                    {'exit': 0},  # pass 2: step_a
                    {'exit': 0},  # pass 3: step_b
                    {'exit': 1, 'findings': [rev_self]},  # pass 4: reviewer self-fail (sets reviewer.last_failure)
                    {'exit': 1, 'findings': [root_blame]},  # pass 5: reviewer blames roster
                    {'exit': 0},  # pass 6: roster
                    {'exit': 0},  # pass 7: step_a
                    {'exit': 0},  # pass 8: step_b
                    {'exit': 0},  # pass 9: reviewer
                ],
            )
            with patch.dict(os.environ, h.env()):
                r = h.runner(limit=12)
                r.start()
                for _ in range(4):
                    r.one_pass()
                self.assertIsNotNone(h.state()['steps']['reviewer']['last_failure'])

                r.one_pass()  # pass 5: blames roster
                snap5 = h.state()
                self.assertEqual(snap5['steps']['roster']['status'], 'needs_retry')
                for dep in ('step_a', 'step_b', 'reviewer'):
                    self.assertEqual(snap5['steps'][dep]['status'], 'pending')
                    self.assertEqual(snap5['steps'][dep]['findings'], [])
                    self.assertEqual(snap5['steps'][dep]['retrigger_findings'], [])
                    self.assertIsNone(snap5['steps'][dep]['last_failure'])

                while not r.state['finished']:
                    r.one_pass()

            final = h.state()
            h.assert_runner_commits(self, final)
            self.assertEqual(final['stop_reason'], 'complete')
            self.assertEqual(final['passes'], 9)

    def test_three_tier_upstream_retrigger_clears_stale_retrigger_failures_on_middle_tier(self):
        # BUG-007 regression: A -> B -> C where C blames B (HB1), B blames A (HA1),
        # A and B rebuild, and C emits HB1 against rebuilt B without premature 'repeated' stop.
        tier_wf = {
            'parameters': ['topic'],
            'protected': ['checks/**', 'prompts/**', 'workflow.json', 'agents.json'],
            'steps': [
                {
                    'id': 'step_a',
                    'prompt': 'prompts/step_a.md',
                    'writes': ['out/{topic}/part_a.json'],
                    'check': f'{sys.executable} checks/verify.py step_a out/{{topic}}/part_a.json',
                },
                {
                    'id': 'step_b',
                    'after': ['step_a'],
                    'prompt': 'prompts/step_b.md',
                    'writes': ['out/{topic}/part_b.json'],
                    'check': f'{sys.executable} checks/verify.py step_b out/{{topic}}/part_b.json',
                },
                {
                    'id': 'reviewer',
                    'after': ['step_b'],
                    'prompt': 'prompts/reviewer.md',
                    'writes': ['out/{topic}/review.json'],
                    'check': f'{sys.executable} checks/verify.py reviewer out/{{topic}}/review.json',
                },
            ],
        }
        hb1 = {'owner': 'step_b', 'check': 'b-align', 'reason': 'step_b needs alignment'}
        ha1 = {'owner': 'step_a', 'check': 'a-root', 'reason': 'step_a missing root field'}
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                workflow=tier_wf,
                actions=[
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},
                    {'write': {'out/lantern/part_b.json': {'ok': True}}},
                    {'write': {'out/lantern/review.json': {'ok': True}}},
                ],
                check_queue=[
                    {'exit': 0},  # pass 1: step_a passes
                    {'exit': 0},  # pass 2: step_b passes
                    {'exit': 1, 'findings': [hb1]},  # pass 3: reviewer blames step_b (HB1)
                    {'exit': 1, 'findings': [ha1]},  # pass 4: step_b blames step_a (HA1) -> clears step_b.retrigger_failures
                    {'exit': 0},  # pass 5: step_a passes
                    {'exit': 0},  # pass 6: step_b rebuilds against new step_a and passes
                    {'exit': 1, 'findings': [hb1]},  # pass 7: reviewer blames rebuilt step_b (HB1) -> must NOT stop yet!
                    {'exit': 0},  # pass 8: step_b passes own check without fixing HB1
                    {'exit': 1, 'findings': [hb1]},  # pass 9: second consecutive HB1 against same step_a -> stops 'repeated'!
                ],
            )
            with patch.dict(os.environ, h.env()):
                r = h.runner(limit=15)
                r.start()
                for _ in range(4):
                    r.one_pass()
                snap4 = h.state()
                self.assertEqual(snap4['steps']['step_a']['status'], 'needs_retry')
                self.assertEqual(snap4['steps']['step_b']['status'], 'pending')
                self.assertEqual(snap4['steps']['step_b']['retrigger_failures'], {})

                for _ in range(3):  # passes 5, 6, 7
                    r.one_pass()
                snap7 = h.state()
                # Pass 7 retriggered step_b cleanly rather than halting prematurely!
                self.assertIsNone(snap7['stop_reason'])
                self.assertFalse(snap7['finished'])
                self.assertEqual(snap7['step_id'], 'step_b')
                self.assertEqual(snap7['steps']['step_b']['status'], 'needs_retry')

                while not r.state['finished']:
                    r.one_pass()

            final = h.state()
            h.assert_runner_commits(self, final)
            self.assertEqual(final['passes'], 9)
            self.assertEqual(final['stop_reason'], 'repeated ' + ralph.failure_id([hb1]))
            self.assertEqual(final['step_id'], 'step_b')

    def test_invalid_finding_owners_halt_immediately_with_check_contract(self):
        cases = [
            (
                'unknown_owner',
                [
                    {'exit': 0},  # roster
                    {'exit': 0},  # step_a
                    {'exit': 0},  # step_b
                    {'exit': 1, 'findings': [{'owner': 'ghost', 'check': 'x', 'reason': 'Unknown step'}]},
                ],
                'reviewer',
                4,
                'ghost',
                'allowed owners: reviewer, roster, step_a, step_b',
            ),
            (
                'sibling_owner',
                [
                    {'exit': 0},  # roster
                    {'exit': 1, 'findings': [{'owner': 'step_b', 'check': 'x', 'reason': 'Blame sibling'}]},
                ],
                'step_a',
                2,
                'step_b',
                'allowed owners: step_a, roster',
            ),
            (
                'downstream_owner',
                [
                    {'exit': 1, 'findings': [{'owner': 'reviewer', 'check': 'x', 'reason': 'Blame downstream'}]},
                ],
                'roster',
                1,
                'reviewer',
                'allowed owners: roster',
            ),
        ]
        for label, queue, failing_step, expected_passes, bad_owner, allowed_text in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmp:
                    out_lines = []
                    h = DagHarness(
                        tmp,
                        actions=[
                            {'write': {'out/lantern/roster.json': {'ok': True}}},
                            {'write': {'out/lantern/part_a.json': {'ok': True}}},
                            {'write': {'out/lantern/part_b.json': {'ok': True}}},
                            {'write': {'out/lantern/review.json': {'ok': True}}},
                        ],
                        check_queue=queue,
                    )
                    state = h.run(self, limit=10, out=out_lines.append)
                    self.assertEqual(state['stop_reason'], 'check contract')
                    self.assertTrue(state['finished'])
                    self.assertEqual(state['passes'], expected_passes)
                    self.assertEqual(state['steps'][failing_step]['attempt_history'][-1]['outcome'], 'check-contract')
                    contract_finding = state['steps'][failing_step]['findings'][0]
                    self.assertEqual(contract_finding['check'], 'check-contract')
                    self.assertIn(bad_owner, contract_finding['reason'])
                    self.assertIn(allowed_text, contract_finding['reason'])
                    self.assertTrue(any(bad_owner in line and allowed_text in line for line in out_lines))

                    progress = (h.root / '.ralph/progress.md').read_text(encoding='utf-8')
                    self.assertIn('check-contract', progress)
                    self.assertIn(bad_owner, progress)
                    self.assertIn(allowed_text, progress)
                    subjects = h.assert_runner_commits(self, state)
                    self.assertEqual(
                        subjects[0],
                        f"ralph {state['run_id']} {failing_step} pass {expected_passes} check-contract",
                    )

    def test_resume_after_check_contract_halt_completes_once_check_is_fixed(self):
        # BUG-009: Resume after stop_reason == 'check contract' resumes halted step and completes cleanly.
        valid_retrigger = {'owner': 'step_a', 'check': 'peer_tag', 'reason': 'Set peer_tag to sync-ok'}
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                actions=[
                    {'write': {'out/lantern/roster.json': {'ok': True}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},
                    {'write': {'out/lantern/part_b.json': {'ok': True}}},
                    {'write': {'out/lantern/review.json': {'ok': False}}},
                    {'write': {'out/lantern/review.json': {'ok': False}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True, 'peer_tag': 'sync-ok'}}},
                    {'write': {'out/lantern/review.json': {'ok': True}}},
                ],
                check_queue=[
                    {'exit': 0},  # pass 1: roster
                    {'exit': 0},  # pass 2: step_a
                    {'exit': 0},  # pass 3: step_b
                    # pass 4: broken check emits unknown owner 'ghost' -> halts with 'check contract'
                    {'exit': 1, 'findings': [{'owner': 'ghost', 'check': 'bad', 'reason': 'typo in owner'}]},
                ],
            )
            halted = h.run(self, agent='stdin_file', limit=10)
            self.assertEqual(halted['stop_reason'], 'check contract')
            self.assertTrue(halted['finished'])
            self.assertEqual(halted['passes'], 4)
            self.assertEqual(halted['step_id'], 'reviewer')

            # Simulate human fixing the check script (queue now emits valid step_a finding, then passes).
            h.set_checks([
                {'exit': 1, 'findings': [valid_retrigger]},  # pass 5: resumed reviewer retriggers step_a
                {'exit': 0},  # pass 6: step_a fixes peer_tag
                {'exit': 0},  # pass 7: reviewer approves
            ])
            resumed = h.run(self, resume=True, agent='arg_stdout', limit=10)
            self.assertEqual(resumed['stop_reason'], 'complete')
            self.assertTrue(resumed['finished'])
            self.assertEqual(resumed['passes'], 7)
            self.assertIsNone(resumed['step_id'])
            self.assertEqual(
                h.called_steps(),
                ['roster', 'step_a', 'step_b', 'reviewer', 'reviewer', 'step_a', 'reviewer'],
            )
            self.assertEqual(len(resumed['steps']['roster']['attempt_history']), 1)
            self.assertEqual(len(resumed['steps']['step_b']['attempt_history']), 1)
            self.assertEqual(resumed['steps']['reviewer']['findings'], [])

    def test_tainted_pass_never_retriggers_upstream_while_clean_mixed_findings_preserve_both(self):
        up_finding = {'owner': 'step_a', 'check': 'peer_tag', 'reason': 'Upstream mismatch'}
        self_finding = {'owner': 'reviewer', 'check': 'format', 'reason': 'Missing summary note'}

        # 1. Tainted passes (paths violation + invalid blocked.json) skip upstream retriggering.
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                actions=[
                    {'write': {'out/lantern/roster.json': {'ok': True}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},
                    {'write': {'out/lantern/part_b.json': {'ok': True}}},
                    # Pass 4: reviewer writes outside writable paths while check emits step_a finding
                    {'write': {'out/lantern/review.json': {'ok': False}, 'stray.md': 'disallowed'}},
                    # Pass 5: reviewer writes invalid blocked.json while check emits step_a finding
                    {'write': {'blocked.json': {'owner': 'reviewer', 'reason': 'bad', 'evidence': []}}},
                ],
                check_queue=[
                    {'exit': 0},
                    {'exit': 0},
                    {'exit': 0},
                    {'exit': 1, 'findings': [up_finding]},
                    {'exit': 1, 'findings': [up_finding]},
                ],
            )
            state = h.run(self, limit=5)
            self.assertEqual(state['stop_reason'], 'limit')
            self.assertEqual(state['step_id'], 'reviewer')
            self.assertEqual(state['steps']['step_a']['status'], 'passed')
            self.assertEqual(state['steps']['step_a']['retrigger_findings'], [])
            self.assertEqual(h.called_steps(), ['roster', 'step_a', 'step_b', 'reviewer', 'reviewer'])

        # 2. Clean mixed self + upstream findings route upstream AND preserve reviewer self-findings.
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                actions=[
                    {'write': {'out/lantern/roster.json': {'ok': True}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},
                    {'write': {'out/lantern/part_b.json': {'ok': True}}},
                    {'write': {'out/lantern/review.json': {'ok': False}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True, 'fixed': True}}},
                    {'write': {'out/lantern/review.json': {'ok': True}}},
                ],
                check_queue=[
                    {'exit': 0},
                    {'exit': 0},
                    {'exit': 0},
                    {'exit': 1, 'findings': [up_finding, self_finding]},
                    {'exit': 0},
                    {'exit': 0},
                ],
            )
            with patch.dict(os.environ, h.env()):
                r = h.runner(limit=10)
                r.start()
                for _ in range(4):
                    r.one_pass()
                snap4 = h.state()
                self.assertEqual(snap4['step_id'], 'step_a')
                self.assertEqual(snap4['steps']['step_a']['status'], 'needs_retry')
                self.assertEqual(snap4['steps']['step_a']['retrigger_findings'], [up_finding])
                self.assertEqual(snap4['steps']['reviewer']['status'], 'needs_retry')
                self.assertEqual(snap4['steps']['reviewer']['findings'], [self_finding])

                r.one_pass()  # pass 5: step_a fixes upstream issue
                r.one_pass()  # pass 6: reviewer runs with preserved self_finding and passes

            final = h.state()
            h.assert_runner_commits(self, final)
            self.assertEqual(final['stop_reason'], 'complete')
            self.assertIn('reviewer · format · Missing summary note', h.calls()[5]['prompt'])


class RepeatedFailureResumeAndPreviewTests(unittest.TestCase):
    def test_self_check_repeated_failure_stops_without_corrupting_passed_upstream(self):
        f1 = {'owner': 'step_a', 'check': 'schema', 'reason': 'Bad field v1'}
        f2 = {'owner': 'step_a', 'check': 'schema', 'reason': 'Bad field v2'}
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                actions=[{'write': {'out/lantern/roster.json': {'ok': True}}}] + [{}] * 4,
                check_queue=[
                    {'exit': 0},
                    {'exit': 1, 'findings': [f1]},
                    {'exit': 1, 'findings': [f2]},
                ],
            )
            state = h.run(self, limit=10)
            self.assertEqual(state['stop_reason'], 'repeated ' + ralph.failure_id([f1]))
            self.assertEqual(state['passes'], 3)
            self.assertEqual(state['step_id'], 'step_a')
            self.assertEqual(state['steps']['roster']['status'], 'passed')
            self.assertEqual(state['steps']['step_a']['status'], 'needs_retry')

    def test_cross_step_ping_pong_stops_after_transitioning_owner_and_logs_pass_failure(self):
        fa_repeat = {'owner': 'step_a', 'check': 'peer_tag', 'reason': 'Still missing peer_tag'}
        fb_new = {'owner': 'step_b', 'check': 'extra', 'reason': 'New issue on step_b'}
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                actions=[
                    {'write': {'out/lantern/roster.json': {'ok': True}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},
                    {'write': {'out/lantern/part_b.json': {'ok': True}}},
                    {'write': {'out/lantern/review.json': {'ok': False}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},  # passes check without fixing review
                    {'write': {'out/lantern/review.json': {'ok': False}}},
                ],
                check_queue=[
                    {'exit': 0},
                    {'exit': 0},
                    {'exit': 0},
                    {'exit': 1, 'findings': [fa_repeat]},
                    {'exit': 0},
                    # Pass 6: step_a repeats while step_b has a new finding -> stop_reason names step_a's fid!
                    {'exit': 1, 'findings': [fa_repeat, fb_new]},
                ],
            )
            state = h.run(self, limit=10)
            expected_owner_fid = ralph.failure_id([fa_repeat])
            expected_pass_fid = ralph.failure_id([fa_repeat, fb_new])
            self.assertEqual(state['stop_reason'], f'repeated {expected_owner_fid}')
            self.assertTrue(state['finished'])
            self.assertEqual(state['passes'], 6)
            # Transition-before-stop: step_a is already queued as next ready step for --resume!
            self.assertEqual(state['step_id'], 'step_a')
            self.assertEqual(state['steps']['step_a']['status'], 'needs_retry')
            self.assertEqual(state['steps']['step_b']['status'], 'needs_retry')
            self.assertEqual(state['steps']['reviewer']['status'], 'pending')
            self.assertEqual(state['steps']['reviewer']['attempt_history'][-1]['outcome'], expected_pass_fid)

            subjects = h.assert_runner_commits(self, state)
            self.assertEqual(subjects[0], f'ralph run-001 reviewer pass 6 {expected_pass_fid}')
            progress_last = (h.root / '.ralph/progress.md').read_text(encoding='utf-8').splitlines()[-1]
            self.assertIn(f'failure {expected_pass_fid}', progress_last)

    def test_distinct_findings_across_retriggers_continue_without_premature_stop(self):
        # Omit 'check' so failure_id hashes (owner, reason) per STORY-022.
        r1 = {'owner': 'step_a', 'reason': 'Missing section alpha'}
        r2 = {'owner': 'step_a', 'reason': 'Missing section beta'}
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                actions=[
                    {'write': {'out/lantern/roster.json': {'ok': True}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},
                    {'write': {'out/lantern/part_b.json': {'ok': True}}},
                    {'write': {'out/lantern/review.json': {'ok': True}}},
                ],
                check_queue=[
                    {'exit': 0},
                    {'exit': 0},
                    {'exit': 0},
                    {'exit': 1, 'findings': [r1]},
                    {'exit': 0},
                    {'exit': 1, 'findings': [r2]},
                    {'exit': 0},
                    {'exit': 0},
                ],
            )
            state = h.run(self, limit=10)
            self.assertEqual(state['stop_reason'], 'complete')
            self.assertEqual(state['passes'], 8)

    def test_limit_protected_halt_and_blocker_preserve_passed_dag_steps(self):
        # Protected file modification mid-diamond preserves passed roster & step_a
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                actions=[
                    {'write': {'out/lantern/roster.json': {'ok': True}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},
                    {'write': {'checks/verify.py': '# tampered\n'}},
                ],
            )
            state = h.run(self, limit=10)
            self.assertEqual(state['stop_reason'], 'checks modified')
            self.assertEqual(state['steps']['roster']['status'], 'passed')
            self.assertEqual(state['steps']['step_a']['status'], 'passed')
            self.assertEqual(state['steps']['step_b']['status'], 'pending')

        # Valid blocked.json mid-diamond preserves passed roster & step_a
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                actions=[
                    {'write': {'out/lantern/roster.json': {'ok': True}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},
                    {'write': {'blocked.json': {
                        'owner': 'step_b',
                        'reason': 'Missing external spec',
                        'evidence': ['Checked prompts/step_b.md'],
                    }}},
                ],
            )
            state = h.run(self, limit=10)
            self.assertEqual(state['stop_reason'], 'blocked')
            self.assertEqual(state['steps']['roster']['status'], 'passed')
            self.assertEqual(state['steps']['step_a']['status'], 'passed')
            self.assertEqual(state['steps']['step_b']['status'], 'pending')

    def test_cross_agent_resume_mid_diamond_after_retrigger_and_after_repeated_ping_pong(self):
        retrigger_f = {'owner': 'step_a', 'check': 'peer_tag', 'reason': 'Align peer_tag with step_b'}
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                actions=[
                    {'write': {'out/lantern/roster.json': {'ok': True}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},
                    {'write': {'out/lantern/part_b.json': {'ok': True}}},
                    {'write': {'out/lantern/review.json': {'ok': False}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True, 'try': 1}}},
                    {'write': {'out/lantern/review.json': {'ok': False}}},
                    {'write': {'out/lantern/part_a.json': {'ok': True, 'try': 2}}},
                    {'write': {'out/lantern/review.json': {'ok': True}}},
                ],
                check_queue=[
                    {'exit': 0},  # pass 1: roster
                    {'exit': 0},  # pass 2: step_a
                    {'exit': 0},  # pass 3: step_b
                    {'exit': 1, 'findings': [retrigger_f]},  # pass 4: reviewer retriggers step_a
                    {'exit': 0},  # pass 5: step_a passes own check
                    {'exit': 1, 'findings': [retrigger_f]},  # pass 6: reviewer repeats -> stops 'repeated ...'
                    {'exit': 0},  # pass 7: resumed step_a fixes
                    {'exit': 0},  # pass 8: reviewer approves
                ],
            )
            # 1. Stop mid-diamond after 2 passes on stdin_file
            s1 = h.run(self, agent='stdin_file', limit=2)
            self.assertEqual(s1['stop_reason'], 'limit')
            self.assertEqual(s1['step_id'], 'step_b')

            # 2. Resume on arg_stdout up to pass 4 (stops right after reviewer retriggers step_a)
            s2 = h.run(self, resume=True, agent='arg_stdout', limit=4)
            self.assertEqual(s2['stop_reason'], 'limit')
            self.assertEqual(s2['step_id'], 'step_a')
            self.assertEqual(s2['steps']['step_a']['status'], 'needs_retry')
            self.assertEqual(s2['steps']['step_b']['status'], 'passed')

            # 3. Preview paused/retriggered DAG with --resume --dry-run
            preview = h.dry_run(resume=True, agent='file_stdout')
            self.assertIn('Step 1: roster [passed]', preview)
            self.assertIn('Step 2: step_a [needs_retry]', preview)
            self.assertIn('Step 3: step_b [passed]', preview)
            self.assertIn('Step 4: reviewer [pending]', preview)

            # 4. Resume on file_stdout until ping-pong repeated stop at pass 6
            s3 = h.run(self, resume=True, agent='file_stdout', limit=8)
            self.assertTrue(s3['stop_reason'].startswith('repeated '))
            self.assertEqual(s3['passes'], 6)
            self.assertEqual(s3['step_id'], 'step_a')

            # 5. Resume after repeated ping-pong stop on stdin_stdout -> runs step_a directly and completes!
            s4 = h.run(self, resume=True, agent='stdin_stdout', limit=10)
            self.assertEqual(s4['stop_reason'], 'complete')
            self.assertEqual(s4['passes'], 8)
            self.assertEqual(len(s4['steps']['roster']['attempt_history']), 1)
            self.assertEqual(len(s4['steps']['step_b']['attempt_history']), 1)
            self.assertIn('Align peer_tag with step_b', h.calls()[6]['prompt'])
            self.assertEqual(
                [c['agent'] for c in h.calls()],
                [
                    'stdin_file', 'stdin_file',
                    'arg_stdout', 'arg_stdout',
                    'file_stdout', 'file_stdout',
                    'stdin_stdout', 'stdin_stdout',
                ],
            )

    def test_resume_rejects_corrupted_or_graph_inconsistent_steps_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(
                tmp,
                actions=[{'write': {'out/lantern/roster.json': {'ok': True}}}],
            )
            base_state = h.run(self, limit=1)
            state_path = h.root / '.ralph/state.json'

            def write_mutated(mutator):
                bad = copy.deepcopy(base_state)
                mutator(bad)
                state_path.write_text(json.dumps(bad, indent=2), encoding='utf-8')
                h.git('add', '.ralph/state.json')
                h.git('commit', '-q', '-m', 'corrupt state fixture')

            mutations = [
                (lambda s: s.pop('steps'), "missing or malformed 'steps'"),
                (lambda s: s.__setitem__('steps', []), "missing or malformed 'steps'"),
                (lambda s: s['steps'].pop('reviewer'), "'steps' mismatch with workflow"),
                (lambda s: s['steps'].__setitem__('extra', {}), "'steps' mismatch with workflow"),
                (lambda s: s['steps']['step_a'].__setitem__('status', 'bogus'), 'invalid status'),
                (
                    # Graph inconsistency: passed step_a depends on pending roster
                    lambda s: (
                        s['steps']['roster'].__setitem__('status', 'pending'),
                        s['steps']['step_a'].__setitem__('status', 'passed'),
                    ),
                    'Inconsistent DAG state.*passed step .*step_a.*non-passed step .*roster',
                ),
                (
                    lambda s: s['steps']['roster'].__setitem__(
                        'findings', [{'owner': 'roster', 'reason': 'stale'}]
                    ),
                    'passed step .*roster.* cannot have active findings',
                ),
                (
                    lambda s: s['steps']['step_a']['retrigger_failures'].__setitem__('step_b', 'abc123'),
                    'is not a downstream dependent',
                ),
                (
                    lambda s: s.__setitem__('step_id', 'reviewer'),
                    'Invalid or non-ready step_id',
                ),
            ]
            for mutator, pattern in mutations:
                write_mutated(mutator)
                with self.assertRaisesRegex(ralph.Stop, pattern):
                    h.run(resume=True, limit=5)

    def test_dry_run_renders_topological_order_and_after_lines_without_side_effects(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = DagHarness(tmp, reverse_declared=True)
            # Flip reviewer's after order to ['step_b', 'step_a'] to verify declared after order display.
            wf_data = json.loads((h.root / 'workflow.json').read_text(encoding='utf-8'))
            wf_data['steps'][0]['after'] = ['step_b', 'step_a']
            (h.root / 'workflow.json').write_text(json.dumps(wf_data, indent=2), encoding='utf-8')
            h.git('add', 'workflow.json')
            h.git('commit', '-q', '-m', 'adjust reviewer after order')

            preview = h.dry_run(agent='arg_stdout')
            expected_fragment = '\n'.join([
                'Step 1: roster',
                '  after: none',
                '  prompt: prompts/roster.md',
                '  writes: out/lantern/roster.json',
                f'  check: {sys.executable} checks/verify.py roster out/lantern/roster.json',
                'Step 2: step_b',
                '  after: roster',
                '  prompt: prompts/step_b.md',
                '  writes: out/lantern/part_b.json',
                f'  check: {sys.executable} checks/verify.py step_b out/lantern/part_b.json',
                'Step 3: step_a',
                '  after: roster',
                '  prompt: prompts/step_a.md',
                '  writes: out/lantern/part_a.json',
                f'  check: {sys.executable} checks/verify.py step_a out/lantern/part_a.json',
                'Step 4: reviewer',
                '  after: step_b, step_a',
                '  prompt: prompts/reviewer.md',
                '  writes: out/lantern/review.json',
                f'  check: {sys.executable} checks/verify.py reviewer out/lantern/review.json',
            ])
            self.assertIn(expected_fragment, preview)
            self.assertEqual(h.calls(), [])
            self.assertEqual(h.git('status', '--porcelain'), '')
            self.assertEqual(h.git('branch', '--list', 'ralph/*').strip(), '')

    def test_diamond_and_two_step_examples_dry_run_and_review_check_contract(self):
        diamond_dir = REPO_ROOT / 'examples/diamond'
        two_step_dir = REPO_ROOT / 'examples/two-step'
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / 'bin'
            bin_dir.mkdir()
            fake_codex = bin_dir / 'codex'
            fake_codex.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
            fake_codex.chmod(0o755)
            env = dict(os.environ, PATH=f"{bin_dir}:{os.environ.get('PATH', '')}")

            for src_dir, param, expected_lines in (
                (
                    two_step_dir,
                    'item=lantern',
                    ['Step 1: spec', '  after: none', 'Step 2: summary', '  after: spec'],
                ),
                (
                    diamond_dir,
                    'topic=lantern',
                    [
                        'Step 1: roster', '  after: none',
                        'Step 2: step_a', '  after: roster',
                        'Step 3: step_b', '  after: roster',
                        'Step 4: reviewer', '  after: step_a, step_b',
                    ],
                ),
            ):
                in_place = subprocess.run(
                    ['bash', str(TOOLS_RALPH), '--param', param, '--dry-run'],
                    cwd=src_dir,
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(in_place.returncode, 0, in_place.stderr)
                for expected in expected_lines:
                    self.assertIn(expected, in_place.stdout)

                copied = Path(tmp) / f'copied-{src_dir.name}'
                shutil.copytree(src_dir, copied)
                subprocess.run(['git', '-C', str(copied), 'init', '-q'], check=True)
                copied_dry = subprocess.run(
                    ['bash', str(TOOLS_RALPH), '--param', param, '--dry-run'],
                    cwd=copied,
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(copied_dry.returncode, 0, copied_dry.stderr)
                for expected in expected_lines:
                    self.assertIn(expected, copied_dry.stdout)

            # Exercise examples/diamond/checks/check_roster.py, check_part.py, and check_review.py directly.
            work = Path(tmp) / 'copied-diamond'
            out_dir = work / 'out/lantern'
            out_dir.mkdir(parents=True)
            (out_dir / 'roster.json').write_text(json.dumps({
                'schema_version': 1,
                'topic': 'lantern',
                'aspects': {'a': 'optics', 'b': 'power-source'},
            }), encoding='utf-8')
            (out_dir / 'part_a.json').write_text(json.dumps({
                'schema_version': 1,
                'topic': 'lantern',
                'aspect': 'a',
                'title': 'optics',
                'summary': 'Glass lens focuses light output evenly.',
            }), encoding='utf-8')
            (out_dir / 'part_b.json').write_text(json.dumps({
                'schema_version': 1,
                'topic': 'lantern',
                'aspect': 'b',
                'title': 'power-source',
                'summary': 'Rechargeable lithium cell powers the lamp.',
                'peer_tag': 'lantern-power-sync',
            }), encoding='utf-8')

            for cmd in (
                [sys.executable, 'checks/check_roster.py', 'out/lantern/roster.json', 'lantern'],
                [sys.executable, 'checks/check_part.py', 'step_a', 'out/lantern/roster.json', 'out/lantern/part_a.json', 'a'],
                [sys.executable, 'checks/check_part.py', 'step_b', 'out/lantern/roster.json', 'out/lantern/part_b.json', 'b'],
            ):
                res = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

            # 1. False-negative review.json -> emits finding owned by 'reviewer'.
            (out_dir / 'review.json').write_text(json.dumps({
                'schema_version': 1,
                'approved': True,
                'findings': [],
            }), encoding='utf-8')
            fn_res = subprocess.run(
                [sys.executable, 'checks/check_review.py', 'out/lantern/part_a.json', 'out/lantern/part_b.json', 'out/lantern/review.json'],
                cwd=work,
                capture_output=True,
                text=True,
            )
            self.assertEqual(fn_res.returncode, 1)
            fn_findings = json.loads(fn_res.stdout)
            self.assertEqual(fn_findings[0]['owner'], 'reviewer')

            # 2. Invalid owner in review.json -> emits finding owned by 'reviewer'.
            (out_dir / 'review.json').write_text(json.dumps({
                'schema_version': 1,
                'approved': False,
                'findings': [{'owner': 'ghost', 'check': 'peer_tag', 'reason': 'bad owner'}],
            }), encoding='utf-8')
            bad_owner_res = subprocess.run(
                [sys.executable, 'checks/check_review.py', 'out/lantern/part_a.json', 'out/lantern/part_b.json', 'out/lantern/review.json'],
                cwd=work,
                capture_output=True,
                text=True,
            )
            self.assertEqual(bad_owner_res.returncode, 1)
            self.assertEqual(json.loads(bad_owner_res.stdout)[0]['owner'], 'reviewer')

            # 3. Valid open mismatch finding in review.json -> emits finding owned by 'step_a'.
            (out_dir / 'review.json').write_text(json.dumps({
                'schema_version': 1,
                'approved': False,
                'findings': [{
                    'owner': 'step_a',
                    'check': 'peer_tag',
                    'reason': 'Set peer_tag to "lantern-power-sync" in out/lantern/part_a.json',
                }],
            }), encoding='utf-8')
            retrig_res = subprocess.run(
                [sys.executable, 'checks/check_review.py', 'out/lantern/part_a.json', 'out/lantern/part_b.json', 'out/lantern/review.json'],
                cwd=work,
                capture_output=True,
                text=True,
            )
            self.assertEqual(retrig_res.returncode, 1)
            retrig_findings = json.loads(retrig_res.stdout)
            self.assertEqual(len(retrig_findings), 1)
            self.assertEqual(retrig_findings[0]['owner'], 'step_a')

            # 4. Aligned peer_tag + zero open findings -> exits 0.
            part_a_aligned = json.loads((out_dir / 'part_a.json').read_text(encoding='utf-8'))
            part_a_aligned['peer_tag'] = 'lantern-power-sync'
            (out_dir / 'part_a.json').write_text(json.dumps(part_a_aligned), encoding='utf-8')
            (out_dir / 'review.json').write_text(json.dumps({
                'schema_version': 1,
                'approved': True,
                'findings': [],
            }), encoding='utf-8')
            ok_res = subprocess.run(
                [sys.executable, 'checks/check_review.py', 'out/lantern/part_a.json', 'out/lantern/part_b.json', 'out/lantern/review.json'],
                cwd=work,
                capture_output=True,
                text=True,
            )
            self.assertEqual(ok_res.returncode, 0, ok_res.stdout + ok_res.stderr)

            # 5. BUG-008: check_part.py handles malformed or non-object roster.json with 'roster'-owned findings (no traceback).
            for bad_roster_raw, expected_check in (
                ('{not valid json', 'roster-json'),
                ('["not", "an", "object"]', 'roster-type'),
                (json.dumps({'schema_version': 1, 'topic': 'lantern', 'aspects': ['a', 'b']}), 'roster-aspects'),
            ):
                (out_dir / 'roster.json').write_text(bad_roster_raw, encoding='utf-8')
                bad_roster_res = subprocess.run(
                    [sys.executable, 'checks/check_part.py', 'step_a', 'out/lantern/roster.json', 'out/lantern/part_a.json', 'a'],
                    cwd=work,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(bad_roster_res.returncode, 1)
                self.assertEqual(bad_roster_res.stderr, '')
                parsed_bad = json.loads(bad_roster_res.stdout)
                self.assertEqual(len(parsed_bad), 1)
                self.assertEqual(parsed_bad[0]['owner'], 'roster')
                self.assertEqual(parsed_bad[0]['check'], expected_check)


if __name__ == '__main__':
    unittest.main()
