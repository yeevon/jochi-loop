"""Standalone runner tests for Feature 01 and Feature 02 using declarative stub agents."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from jochi import runner as jochi
from jochi import state as state_store
from tests.harness import CHECK_SCRIPT, PROTECTED, REPO_ROOT, STUB, TOOLS_JOCHI_LOOP, RepoHarness, two_step_workflow



class ExternalCheckTests(unittest.TestCase):
    def test_exit_zero_advances_and_completes_two_step_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}, 'message': 'Step 1 done.\n'},
                {'write': {'out/alpha/two.json': {'ok': True}}, 'message': 'Step 2 done.\n'},
            ])
            state = h.run()
            self.assertEqual(state['stop_reason'], 'complete')
            self.assertTrue(state['finished'])
            self.assertEqual(state['passes'], 2)
            self.assertEqual(state['steps']['step1']['status'], 'passed')
            self.assertEqual(state['steps']['step2']['status'], 'passed')
            self.assertIsNone(state['step_id'])
            self.assertEqual(state['agent'], 'stdin_file')
            self.assertEqual(len(h.calls()), 2)

    def test_agent_claim_never_overrides_failing_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(
                tmp,
                actions=[{'message': 'All checks pass. Everything is complete!'}] * 2,
                check_queue=[
                    {'exit': 1, 'findings': [{'owner': 'step1', 'check': 'c1', 'reason': 'Missing field a'}]},
                    {'exit': 1, 'findings': [{'owner': 'step1', 'check': 'c2', 'reason': 'Missing field b'}]},
                ],
            )
            state = h.run(limit=2)
            self.assertEqual(state['steps']['step1']['status'], 'needs_retry')
            self.assertEqual(state['step_id'], 'step1')
            self.assertEqual(state['stop_reason'], 'limit')
            self.assertIn('All checks pass', (h.root / '.jochi/runs/run-001/pass-01.md').read_text(encoding='utf-8'))
            self.assertTrue(all('Step step1' in c['prompt'].splitlines()[0] for c in h.calls()))

    def test_non_json_or_empty_failing_check_output_recorded_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(
                tmp,
                check_queue=[
                    {'exit': 2, 'raw_stdout': 'Traceback: boom\n', 'stderr': 'ValueError: bad'},
                ],
            )
            state = h.run(limit=1)
            self.assertEqual(state['step_id'], 'step1')
            self.assertEqual(len(state['steps']['step1']['findings']), 1)
            finding = state['steps']['step1']['findings'][0]
            self.assertEqual(finding['owner'], 'step1')
            self.assertEqual(finding['check'], 'check-output')
            self.assertIn('Traceback: boom', finding['reason'])
            self.assertIn('ValueError: bad', finding['reason'])

    def test_failure_id_uses_reason_when_check_field_omitted(self):
        f1 = [{'owner': 'step1', 'reason': 'Missing title'}]
        f2 = [{'owner': 'step1', 'reason': 'Missing summary'}]
        self.assertNotEqual(jochi.failure_id(f1), jochi.failure_id(f2))
        self.assertEqual(jochi.failure_id(f1 + f2), jochi.failure_id(f2 + f1))

        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(
                tmp,
                check_queue=[
                    {'exit': 1, 'findings': f1},
                    {'exit': 1, 'findings': f2},
                ],
            )
            state = h.run(limit=2)
            self.assertEqual(state['stop_reason'], 'limit')
            self.assertEqual(state['passes'], 2)


class AgentSelectionAndInvocationTests(unittest.TestCase):
    def test_four_invocation_modes_deliver_prompt_and_capture_final_message(self):
        modes = [
            ('stdin_file', 'stdin'),
            ('stdin_stdout', 'stdin'),
            ('arg_stdout', 'arg'),
            ('file_stdout', 'file'),
        ]
        for agent_name, expected_mode in modes:
            with self.subTest(agent=agent_name):
                with tempfile.TemporaryDirectory() as tmp:
                    msg1 = f'Finished step 1 via {agent_name}.\n'
                    h = RepoHarness(tmp, actions=[
                        {'write': {'out/alpha/one.json': {'ok': True}}, 'message': msg1},
                    ])
                    state = h.run(agent=agent_name, limit=10, pause_after=1)
                    self.assertEqual(state['stop_reason'], 'limit')
                    self.assertEqual(state['agent'], agent_name)

                    calls = h.calls()
                    self.assertEqual(len(calls), 1)
                    for idx, call in enumerate(calls, start=1):
                        self.assertEqual(call['agent'], agent_name)
                        self.assertEqual(Path(call['cwd']).resolve(), h.root.resolve())
                        self.assertEqual(call['prompt_mode'], expected_mode)
                        self.assertIn(f'Step step{idx}', call['prompt'])
                        self.assertIn('out/alpha/one.json', call['prompt'])
                        if expected_mode in ('arg', 'file'):
                            self.assertEqual(call['stdin'], '')
                        else:
                            self.assertEqual(call['stdin'], call['prompt'])
                        if '-o' in call['args']:
                            temp_msg = Path(call['args'][call['args'].index('-o') + 1])
                            self.assertFalse(temp_msg.exists(), 'Temporary message_file must be cleaned up')
                        if '--prompt-file' in call['args']:
                            temp_prompt = Path(call['args'][call['args'].index('--prompt-file') + 1])
                            self.assertFalse(temp_prompt.exists(), 'Temporary prompt_file must be cleaned up')

                    self.assertEqual(
                        (h.root / '.jochi/runs/run-001/pass-01.md').read_text(encoding='utf-8'),
                        msg1,
                    )

    def test_stdout_agent_falls_back_to_stderr_when_stdout_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {
                    'write': {'out/alpha/one.json': {'ok': True}},
                    'message': '',
                    'stderr': 'diagnostic warning from agent\n',
                    'exit': 0,
                },
            ])
            state = h.run(agent='stdin_stdout', limit=1)
            self.assertEqual(state['step_id'], 'step2')
            self.assertEqual(state['steps']['step1']['status'], 'passed')
            saved_msg = (h.root / '.jochi/runs/run-001/pass-01.md').read_text(encoding='utf-8')
            self.assertIn('No final message (agent exited 0).', saved_msg)
            self.assertIn('diagnostic warning from agent', saved_msg)

    def test_unknown_agent_and_missing_executable_fail_before_branch_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp)
            initial_branch = h.git('branch', '--show-current').strip()

            with self.assertRaisesRegex(jochi.Stop, r"Unknown agent 'nonexistent'.*stdin_file"):
                h.run(agent='nonexistent')
            self.assertEqual(h.git('branch', '--show-current').strip(), initial_branch)
            self.assertEqual(h.git('branch', '--list', 'jochi/*').strip(), '')
            self.assertEqual(h.calls(), [])

            broken_agents = Path(tmp) / 'broken-agents.json'
            broken_agents.write_text(json.dumps({
                'agents': {
                    'ghost': {'command': ['missing-binary-for-jochi-test']},
                },
                'default_agent': 'ghost',
            }), encoding='utf-8')

            with self.assertRaisesRegex(jochi.Stop, 'executable not found'):
                h.run(agents=str(broken_agents))
            self.assertEqual(h.git('branch', '--show-current').strip(), initial_branch)
            self.assertEqual(h.git('branch', '--list', 'jochi/*').strip(), '')

    def test_missing_cwd_rejected_before_branch_creation_and_relative_command_runs_in_subdir_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}, 'message': 'Subdir pass 1.\n'},
                {'write': {'out/alpha/two.json': {'ok': True}}, 'message': 'Subdir pass 2.\n'},
            ])
            (h.root / 'bin').mkdir()
            rel_stub = h.root / 'bin/stub-agent'
            rel_stub.write_text(STUB.format(python=sys.executable), encoding='utf-8')
            rel_stub.chmod(0o755)
            h.git('add', 'bin/stub-agent')
            h.git('commit', '-q', '-m', 'add repo-relative stub agent')
            initial_branch = h.git('branch', '--show-current').strip()

            custom_agents = Path(tmp) / 'subdir-agents.json'
            custom_agents.write_text(json.dumps({
                'agents': {
                    'rel_sub': {
                        'command': ['bin/stub-agent', '--name', 'rel_sub', '-C', '{workdir}', '--stdout'],
                        'cwd': '{workdir}/sub',
                    },
                },
                'default_agent': 'rel_sub',
            }), encoding='utf-8')

            with self.assertRaisesRegex(jochi.Stop, "working directory 'cwd' not found"):
                h.run(agents=str(custom_agents))
            self.assertEqual(h.git('branch', '--show-current').strip(), initial_branch)
            self.assertEqual(h.git('branch', '--list', 'jochi/*').strip(), '')
            self.assertEqual(h.calls(), [])

            (h.root / 'sub').mkdir()
            (h.root / 'sub/.gitkeep').write_text('', encoding='utf-8')
            h.git('add', 'sub/.gitkeep')
            h.git('commit', '-q', '-m', 'add agent working subdirectory')

            state = h.run(agents=str(custom_agents))
            self.assertEqual(state['stop_reason'], 'complete')
            self.assertEqual(state['passes'], 2)
            calls = h.calls()
            self.assertEqual(len(calls), 2)
            self.assertTrue(all(Path(c['cwd']).resolve() == (h.root / 'sub').resolve() for c in calls))


RECEIPT_CHECK = '''import pathlib, sys
with open(sys.argv[1], 'a', encoding='utf-8') as log:
    log.write('run\\n')
receipt = pathlib.Path('receipts/step1.txt')
receipt.parent.mkdir(exist_ok=True)
with receipt.open('a', encoding='utf-8') as stream:
    stream.write('run\\n')
sys.exit(0 if pathlib.Path('out/alpha/one.json').is_file() else 1)
'''


class CheckSideEffectTests(unittest.TestCase):
    # F-04 / D-04: an agent that runs the check as the prompt shows it does not fail its pass on the
    # check's own writes; the runner's check run keeps its writes in the pass commit.
    def run_receipt_pass(self, tmp, *, wrapped):
        log = Path(tmp) / 'check-runs.log'
        check = f'{sys.executable} checks/receipt.py {log}'
        agent_command = f"{shlex.quote(str(jochi.CLI))} --run-check {shlex.quote(check)}" if wrapped else check
        workflow = {
            'parameters': ['item'],
            'protected': list(PROTECTED),
            'steps': [{'id': 'step1', 'prompt': 'prompts/step1.md', 'writes': ['out/{item}/*.json'], 'check': check}],
        }
        h = RepoHarness(
            tmp, workflow=workflow, files={'checks/receipt.py': RECEIPT_CHECK},
            actions=[{'write': {'out/alpha/one.json': {'ok': True}}, 'run': [agent_command]}],
        )
        state = h.run(limit=1)
        return h, state, log, agent_command

    def test_agent_check_run_through_the_prompt_command_leaves_no_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            h, state, log, agent_command = self.run_receipt_pass(tmp, wrapped=True)
            self.assertIn(f'Run `{agent_command}` from the repository root', h.calls()[0]['prompt'])
            self.assertEqual(log.read_text(encoding='utf-8'), 'run\n' * 2)
            self.assertEqual(state['stop_reason'], 'complete')
            self.assertEqual(state['steps']['step1']['attempt_history'][-1]['outcome'], 'pass')
            self.assertEqual(h.git('show', f"{state['branch']}:receipts/step1.txt"), 'run\n')
            self.assertEqual(h.git('status', '--porcelain'), '')

    def test_agent_check_run_sees_the_same_step_variables_as_the_runner_check_run(self):
        # F-14: the agent session carries JOCHI_STEP and JOCHI_ANCESTORS, so the wrapped check it runs
        # reads the same values as the runner's own check run.
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'env.log'
            check = f'{sys.executable} checks/env.py {log}'
            agent_command = f"{shlex.quote(str(jochi.CLI))} --run-check {shlex.quote(check)}"
            workflow = {
                'parameters': ['item'],
                'protected': list(PROTECTED),
                'steps': [
                    {'id': 'step1', 'prompt': 'prompts/step1.md', 'writes': ['out/{item}/one.json'], 'check': check},
                    {'id': 'step2', 'prompt': 'prompts/step1.md', 'writes': ['out/{item}/two.json'], 'check': check,
                     'after': ['step1']},
                ],
            }
            env_check = (
                'import os, sys\n'
                "with open(sys.argv[1], 'a', encoding='utf-8') as log:\n"
                "    log.write(os.environ['JOCHI_STEP'] + ' ' + os.environ['JOCHI_ANCESTORS'] + '\\n')\n"
            )
            h = RepoHarness(
                tmp, workflow=workflow, files={'checks/env.py': env_check},
                actions=[
                    {'write': {'out/alpha/one.json': {'ok': True}}, 'run': [agent_command]},
                    {'write': {'out/alpha/two.json': {'ok': True}}, 'run': [agent_command]},
                ],
            )
            state = h.run(limit=2)
            self.assertEqual(state['stop_reason'], 'complete')
            h.assert_runner_commits(state)
            self.assertEqual(
                log.read_text(encoding='utf-8').splitlines(),
                ['step1 []', 'step1 []', 'step2 ["step1"]', 'step2 ["step1"]'],
            )

    def test_run_check_cli_runs_at_the_root_and_passes_output_and_exit_code_through(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp)
            (h.root / 'out').mkdir()
            command = "pwd; echo receipt > receipt.txt; echo oops >&2; exit 4"
            result = subprocess.run(
                ['bash', str(TOOLS_JOCHI_LOOP), '--run-check', command],
                cwd=h.root / 'out', capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 4)
            self.assertEqual(result.stdout, f'{h.root.resolve()}\n')
            self.assertEqual(result.stderr, 'oops\n')
            self.assertFalse((h.root / 'receipt.txt').exists())
            self.assertEqual(h.subjects(), ['initial'])

            outside = subprocess.run(
                ['bash', str(TOOLS_JOCHI_LOOP), '--run-check', 'true'], cwd=tmp, capture_output=True, text=True,
            )
            self.assertEqual(outside.returncode, 1)
            self.assertTrue(outside.stderr.startswith('jochi-loop stopped: git failed: rev-parse --show-toplevel'))

    def test_run_check_flag_in_process_returns_the_check_exit_code_and_stops_outside_a_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp)
            previous = os.getcwd()
            try:
                os.chdir(h.root)
                self.assertEqual(jochi.main(['--run-check', 'echo x > receipt.txt; exit 5']), 5)
                self.assertFalse((h.root / 'receipt.txt').exists())
                os.chdir(tmp)
                with patch('sys.stderr') as stderr:
                    self.assertEqual(jochi.main(['--run-check', 'true']), 1)
                written = ''.join(call.args[0] for call in stderr.write.call_args_list)
                self.assertTrue(written.startswith('jochi-loop stopped: git failed: rev-parse --show-toplevel'))
            finally:
                os.chdir(previous)

    def test_bare_check_run_by_the_agent_still_fails_the_pass_on_its_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            h, state, log, _ = self.run_receipt_pass(tmp, wrapped=False)
            self.assertEqual(log.read_text(encoding='utf-8'), 'run\n' * 2)
            self.assertEqual(state['steps']['step1']['findings'][0]['check'], 'paths')
            self.assertIn('receipts/step1.txt', state['steps']['step1']['findings'][0]['reason'])


class PathEnforcementTests(unittest.TestCase):
    def test_editing_protected_file_reverts_all_and_halts(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[{
                'write': {
                    'checks/verify.py': 'import sys; sys.exit(0)\n',
                    'out/alpha/one.json': {'ok': True},
                },
            }])
            state = h.run(limit=5)
            self.assertEqual(state['stop_reason'], 'checks modified')
            self.assertEqual(len(h.calls()), 1)
            self.assertEqual((h.root / 'checks/verify.py').read_text(encoding='utf-8'), CHECK_SCRIPT)
            self.assertFalse((h.root / 'out/alpha/one.json').exists())

    def test_editing_jochi_state_halts_with_checks_modified(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[{
                'write': {'.jochi/state.json': '{"forged": true}'},
            }])
            state = h.run(limit=5)
            self.assertEqual(state['stop_reason'], 'checks modified')
            self.assertNotIn('forged', h.state())
            self.assertEqual(h.state()['step_id'], 'step1')
            self.assertEqual(h.state()['steps']['step1']['status'], 'pending')

    def test_outside_writes_and_nested_single_star_reverted_while_valid_writes_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[{
                'write': {
                    'out/alpha/one.json': {'ok': True},
                    'out/alpha/nested/extra.json': {'stray': True},
                    'notes.txt': 'stray note',
                },
            }])
            state = h.run(limit=1)
            self.assertTrue((h.root / 'out/alpha/one.json').is_file())
            self.assertFalse((h.root / 'out/alpha/nested/extra.json').exists())
            self.assertFalse((h.root / 'notes.txt').exists())
            self.assertEqual(state['step_id'], 'step1')
            step1_findings = state['steps']['step1']['findings']
            self.assertEqual(step1_findings[0]['check'], 'paths')
            self.assertIn('out/alpha/nested/extra.json', step1_findings[0]['reason'])
            self.assertIn('notes.txt', step1_findings[0]['reason'])

    def test_repo_root_blocked_json_allowed_and_stops_run(self):
        blocker = {
            'owner': 'step1',
            'reason': 'Input specification is missing required table',
            'evidence': ['Checked repository root and prompts/step1.md'],
        }
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[{'write': {'blocked.json': blocker}}])
            state = h.run(limit=5)
            self.assertEqual(state['stop_reason'], 'blocked')
            self.assertEqual(state['passes'], 1)
            self.assertTrue((h.root / 'blocked.json').is_file())

        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'blocked.json': {'owner': 'step1', 'reason': 'incomplete', 'evidence': []}}},
            ])
            state = h.run(limit=1)
            self.assertEqual(state['stop_reason'], 'limit')
            self.assertFalse((h.root / 'blocked.json').exists())

    def test_valid_blocked_json_not_overwritten_by_repeated_paths_finding(self):
        blocker = {
            'owner': 'step1',
            'reason': 'Upstream data file missing',
            'evidence': ['Checked prompts/step1.md and input paths'],
        }
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'stray.txt': 'attempt 1'}},
                {'write': {'stray.txt': 'attempt 2', 'blocked.json': blocker}},
            ])
            state = h.run(limit=5)
            self.assertEqual(state['stop_reason'], 'blocked')
            self.assertTrue(state['finished'])
            self.assertEqual(state['passes'], 2)
            self.assertFalse((h.root / 'stray.txt').exists())
            self.assertTrue((h.root / 'blocked.json').is_file())

    def test_invalid_blocked_json_reverted_and_rejected_even_when_step_output_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {
                    'write': {
                        'out/alpha/one.json': {'ok': True},
                        'blocked.json': {'owner': 'step1', 'reason': 'bad', 'evidence': []},
                    },
                },
                {'write': {'out/alpha/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}}},
            ])
            state = h.run(limit=5)
            self.assertEqual(state['stop_reason'], 'complete')
            self.assertEqual(state['passes'], 3)
            self.assertFalse((h.root / 'blocked.json').exists())
            tracked = h.git('ls-tree', '-r', '--name-only', 'HEAD').splitlines()
            self.assertNotIn('blocked.json', tracked)


class StateHistoryAndResumeTests(unittest.TestCase):
    def test_refuse_dirty_tree_and_missing_prompt_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp)
            (h.root / 'dirty.txt').write_text('uncommitted', encoding='utf-8')
            with self.assertRaisesRegex(jochi.Stop, 'Uncommitted'):
                h.run()
            self.assertEqual(h.calls(), [])

        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp)
            h.git('rm', '-q', 'prompts/step2.md')
            h.git('commit', '-q', '-m', 'remove step2 prompt')
            with self.assertRaisesRegex(jochi.Stop, 'Missing prompt file'):
                h.run()
            self.assertNotIn('jochi/', h.git('branch', '--show-current'))

    def test_per_pass_state_schema_commits_and_progress_lines_with_no_temp_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': False, 'error': 'first defect'}}},
                {'write': {'out/alpha/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}}},
            ])
            with patch.dict(os.environ, h.env()):
                r = h.runner(limit=5)
                r.start()
                r.one_pass()
                snap = h.state()
                self.assertEqual(
                    set(snap.keys()),
                    {
                        'run_id', 'workflow', 'params', 'agent', 'branch', 'step_id',
                        'steps', 'passes', 'stop_reason', 'finished', 'start_ref', 'computed',
                    },
                )
                self.assertEqual(
                    (snap['run_id'], snap['agent'], snap['passes'], snap['step_id'], snap['finished']),
                    ('run-001', 'stdin_file', 1, 'step1', False),
                )
                self.assertEqual(snap['steps']['step1']['status'], 'needs_retry')
                self.assertEqual(snap['steps']['step2']['status'], 'pending')
                r.one_pass()
                r.one_pass()

            final = h.state()
            self.assertEqual(final['stop_reason'], 'complete')
            self.assertEqual(
                sorted(p.name for p in (h.root / '.jochi').iterdir()),
                ['progress.md', 'runs', 'state.json'],
            )
            self.assertEqual(h.git('branch', '--show-current').strip(), 'jochi/run-001')
            subjects = h.subjects()
            self.assertEqual(subjects[0], 'jochi run-001 step2 pass 3 pass')
            self.assertEqual(subjects[1], 'jochi run-001 step1 pass 2 pass')
            self.assertTrue(subjects[2].startswith('jochi run-001 step1 pass 1 '))

            lines = (h.root / '.jochi/progress.md').read_text(encoding='utf-8').splitlines()
            commits = h.git('log', '--reverse', '--format=%H %P').splitlines()[1:]
            self.assertEqual(len(lines), 3)
            for line, commit in zip(lines, commits):
                parent = commit.split()[1]
                self.assertIn(' · agent stdin_file · ', line)
                self.assertIn('base ' + parent[:12], line)
            self.assertIn('check exit 1', lines[0])
            self.assertIn('check exit 0 · failure none', lines[1])

    def test_resume_restores_params_and_rejects_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}}},
            ])
            with patch.dict(os.environ, h.env()):
                r = h.runner(agent='arg_stdout', limit=5)
                r.start()
                r.one_pass()
            first = h.state()
            self.assertEqual(
                (first['stop_reason'], first['step_id'], first['finished'], first['agent']),
                (None, 'step2', False, 'arg_stdout'),
            )

            with self.assertRaisesRegex(jochi.Stop, 'Unfinished run run-001 at step step2'):
                h.run()

            with self.assertRaisesRegex(jochi.Stop, 'Conflicting --param'):
                h.run(resume=True, params=['item=beta'])

            with self.assertRaisesRegex(jochi.Stop, 'Conflicting --workflow'):
                h.run(resume=True, workflow='other.json')

            dry_resumed = h.dry_run(resume=True)
            self.assertIn('Run run-001 · branch jochi/run-001', dry_resumed)
            self.assertIn('Agent: arg_stdout', dry_resumed)
            self.assertIn('Parameters: item=alpha', dry_resumed)

            # Resuming without --agent reuses the agent saved in state.json.
            resumed = h.run(resume=True, limit=3)
            self.assertEqual(resumed['stop_reason'], 'complete')
            self.assertEqual(resumed['passes'], 2)
            self.assertEqual(resumed['agent'], 'arg_stdout')
            self.assertEqual(resumed['params'], {'item': 'alpha'})
            self.assertEqual([c['agent'] for c in h.calls()], ['arg_stdout', 'arg_stdout'])

    def test_cross_agent_resume_after_limit_skips_completed_step_and_logs_both_agents(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}, 'message': 'Agent A step 1.\n'},
                {'write': {'out/alpha/two.json': {'ok': True}}, 'message': 'Agent B step 2.\n'},
            ])
            first = h.run(agent='stdin_file', limit=10, pause_after=1)
            self.assertEqual(first['stop_reason'], 'limit')
            self.assertTrue(first['finished'])
            self.assertEqual(first['steps']['step1']['status'], 'passed')
            self.assertEqual(first['steps']['step2']['status'], 'pending')
            self.assertEqual(first['step_id'], 'step2')
            self.assertEqual(first['passes'], 1)
            self.assertEqual(first['agent'], 'stdin_file')

            # Switch away from jochi/run-001 before --resume to verify branch-switch commit auditing (BUG-009).
            h.git('switch', '-q', '-c', 'scratch-inspect')
            h.git('commit', '-q', '--allow-empty', '-m', 'scratch inspection commit')

            resumed = h.run(resume=True, agent='arg_stdout', limit=3)
            self.assertEqual(resumed['stop_reason'], 'complete')
            self.assertTrue(resumed['finished'])
            self.assertEqual(resumed['passes'], 2)
            self.assertEqual(resumed['agent'], 'arg_stdout')

            calls = h.calls()
            self.assertEqual([c['agent'] for c in calls], ['stdin_file', 'arg_stdout'])
            self.assertIn('Step step1', calls[0]['prompt'])
            self.assertIn('Step step2', calls[1]['prompt'])

            progress_lines = (h.root / '.jochi/progress.md').read_text(encoding='utf-8').splitlines()
            self.assertEqual(len(progress_lines), 2)
            self.assertIn(' · agent stdin_file · step step1 · pass 1 · ', progress_lines[0])
            self.assertIn(' · agent arg_stdout · step step2 · pass 2 · ', progress_lines[1])

            with self.assertRaisesRegex(jochi.Stop, 'already complete'):
                h.run(resume=True, agent='stdin_stdout', limit=5)
            with self.assertRaisesRegex(jochi.Stop, 'already complete'):
                h.dry_run(resume=True, agent='stdin_stdout')

    def test_cross_agent_resume_after_repeated_failure_clears_failure_and_keeps_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(
                tmp,
                actions=[
                    {'write': {'out/alpha/one.json': {'ok': False, 'error': 'missing count'}}},
                    {'write': {'out/alpha/one.json': {'ok': False, 'error': 'still missing count'}}},
                    {'write': {'out/alpha/one.json': {'ok': True}}},
                    {'write': {'out/alpha/two.json': {'ok': True}}},
                ],
            )
            stopped = h.run(agent='stdin_file', limit=5)
            self.assertTrue(stopped['stop_reason'].startswith('repeated '))
            self.assertEqual(stopped['passes'], 2)
            self.assertEqual(stopped['step_id'], 'step1')
            self.assertEqual(stopped['steps']['step1']['status'], 'needs_retry')

            resumed = h.run(resume=True, agent='file_stdout', limit=6)
            self.assertEqual(resumed['stop_reason'], 'complete')
            self.assertEqual(resumed['passes'], 4)
            self.assertEqual(resumed['agent'], 'file_stdout')

            calls = h.calls()
            self.assertEqual([c['agent'] for c in calls], ['stdin_file', 'stdin_file', 'file_stdout', 'file_stdout'])
            self.assertIn('still missing count', calls[2]['prompt'])

    def test_resume_after_blocked_refuses_until_blocked_json_removed_and_stopped_run_allows_fresh_run(self):
        blocker = {
            'owner': 'step1',
            'reason': 'Need upstream decision',
            'evidence': ['Checked prompts/step1.md'],
        }
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'blocked.json': blocker}},
                {'write': {'out/alpha/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}}},
                {'write': {'out/alpha/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}}},
            ])
            blocked_state = h.run(agent='stdin_file', limit=5)
            self.assertEqual(blocked_state['stop_reason'], 'blocked')
            self.assertTrue(blocked_state['finished'])

            with self.assertRaisesRegex(jochi.Stop, 'remove blocked.json'):
                h.run(resume=True, agent='stdin_stdout', limit=5)
            self.assertEqual(len(h.calls()), 1)

            h.git('rm', '-q', 'blocked.json')
            h.git('commit', '-q', '-m', 'resolve blocker')

            resumed = h.run(resume=True, agent='stdin_stdout', limit=5, manual_subjects=('resolve blocker',))
            self.assertEqual(resumed['stop_reason'], 'complete')
            self.assertEqual(resumed['run_id'], 'run-001')
            self.assertEqual(resumed['passes'], 3)
            self.assertEqual(resumed['agent'], 'stdin_stdout')

            # Starting WITHOUT --resume after a finished run creates run-002, from the start branch (F-18).
            with self.assertRaisesRegex(jochi.Stop, 'On run branch jochi/run-001'):
                h.run(agent='arg_stdout', limit=5)
            h.git('switch', '-q', *resumed['start_ref'])
            fresh = h.run(agent='arg_stdout', limit=5)
            self.assertEqual(fresh['run_id'], 'run-002')
            self.assertEqual(fresh['stop_reason'], 'complete')
            self.assertEqual(fresh['agent'], 'arg_stdout')


class DryRunAndCliTests(unittest.TestCase):
    def test_cli_program_name_is_jochi_loop(self):
        # BUG-019: usage and argument errors name the command users type.
        import subprocess
        result = subprocess.run([str(TOOLS_JOCHI_LOOP), '--help'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
        self.assertTrue(result.stdout.startswith('usage: jochi-loop '), result.stdout[:80])
        bad = subprocess.run([str(TOOLS_JOCHI_LOOP), '--limit', 'x'], capture_output=True, text=True)
        self.assertEqual(bad.returncode, 2)
        self.assertIn('jochi-loop: error:', bad.stderr)

    def test_dry_run_previews_agent_command_template_and_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp)
            preview = h.dry_run(agent='arg_stdout')
            self.assertIn('Run run-001 · branch jochi/run-001 · workflow workflow.json', preview)
            self.assertIn(
                'Agent: arg_stdout · command: stub-agent --name arg_stdout --prompt-arg {prompt} --stdout',
                preview,
            )
            self.assertIn('Pass limit: 20 per step', preview)
            self.assertIn('Protected: checks/**, prompts/**, workflow.json, agents.json, .jochi/**, .jochi', preview)
            self.assertIn('Step 1: step1', preview)
            self.assertIn('writes: out/alpha/*.json', preview)
            self.assertIn('out/alpha/two.json', preview)
            self.assertEqual(h.calls(), [])
            self.assertEqual(h.git('status', '--porcelain'), '')
            branches = h.git('branch', '--format=%(refname:short)').split()
            self.assertEqual(len(branches), 1)

            with self.assertRaisesRegex(jochi.Stop, "Unknown agent 'bogus'"):
                h.dry_run(agent='bogus')

    def test_cli_wrapper_runs_and_resumes_across_agents_in_external_target_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/beta/one.json': {'ok': False}}, 'message': 'Not yet.\n'},
                {'write': {'out/beta/one.json': {'ok': True}}, 'message': 'Done 1.\n'},
                {'write': {'out/beta/two.json': {'ok': True}}, 'message': 'Done 2.\n'},
            ])
            dry = h.cli('--param', 'item=beta', '--agent', 'file_stdout', '--dry-run')
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertIn('Agent: file_stdout · command: stub-agent --name file_stdout --prompt-file {prompt_file} --stdout', dry.stdout)
            self.assertIn('out/beta/one.json', dry.stdout)

            bad = h.cli('--dry-run')
            self.assertEqual(bad.returncode, 1)
            self.assertIn('Missing required parameter', bad.stderr)

            part1 = h.cli('--param', 'item=beta', '--agent', 'stdin_file', '--limit', '1')
            self.assertEqual(part1.returncode, 1)
            self.assertEqual(h.state()['stop_reason'], 'limit')
            # F-10: --limit is per step; step1 failed its one allowed pass.
            self.assertEqual(part1.stdout.splitlines()[-3:], [
                'Step step1 reached the limit of 1 passes',
                'Stopped: limit · run-001 · step step1 · loop 1 · 1 passes',
                f"On branch jochi/run-001. To return: git switch {h.state()['start_ref'][0]}",
            ])

            part2 = h.cli('--resume', '--agent', 'stdin_stdout', '--limit', '3')
            self.assertEqual(part2.returncode, 0, part2.stderr)
            self.assertEqual(h.state()['stop_reason'], 'complete')
            self.assertEqual(h.state()['agent'], 'stdin_stdout')
            self.assertFalse((REPO_ROOT / '.jochi').exists())



class PassLimitPerStepTests(unittest.TestCase):
    # F-10: --limit caps each step's passes; the run's loop is the most passes any one step has had.
    def review_loop(self, tmp, rounds):
        actions, queue = [], []
        for n in range(1, rounds + 1):
            actions += [{'write': {'out/alpha/one.json': {'ok': True, 'n': n}}},
                        {'write': {'out/alpha/two.json': {'ok': True, 'n': n}}}]
            queue += [{'exit': 0}, {'exit': 1, 'findings': [{'owner': 'step1', 'check': f'round-{n}', 'reason': 'Redo'}]}]
        workflow = two_step_workflow()
        workflow['steps'][1]['after'] = ['step1']  # step2 reviews step1 and may send work back to it
        return RepoHarness(tmp, workflow=workflow, actions=actions, check_queue=queue)

    def test_a_review_loop_is_counted_in_rounds_not_total_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = self.review_loop(tmp, 3)
            out = []
            state = h.run(limit=3, out=out.append)
            self.assertEqual((state['stop_reason'], state['passes'], state['step_id']), ('limit', 6, 'step1'))
            self.assertEqual([len(state['steps'][sid]['attempt_history']) for sid in ('step1', 'step2')], [3, 3])
            self.assertEqual(out[-3:-1], [
                'Step step1 reached the limit of 3 passes',
                f"Stopped: limit · {state['run_id']} · step step1 · loop 3 · 6 passes",
            ])
            progress = (h.root / '.jochi/progress.md').read_text(encoding='utf-8').splitlines()
            self.assertIn('step step1 · pass 5 · attempt 3 ·', progress[4])
            self.assertIn('step step2 · pass 6 · attempt 3 ·', progress[5])

            h.script([{'write': {'out/alpha/one.json': {'ok': True}}}, {'write': {'out/alpha/two.json': {'ok': True}}}])
            resumed = h.run(resume=True, limit=4)
            self.assertEqual((resumed['stop_reason'], resumed['passes']), ('complete', 8))
            self.assertEqual(state_store.loop_count(resumed), 4)

    def test_loop_count_is_the_most_passes_of_any_step(self):
        state = {'steps': {
            'a': {'attempt_history': [{}]}, 'b': {'attempt_history': [{}]}, 'c': {'attempt_history': [{}, {}]},
        }}
        self.assertEqual(state_store.loop_count(state), 2)
        self.assertEqual(state_store.loop_count({'steps': {}}), 0)
        self.assertEqual(state_store.step_passes(state, 'c'), 2)




class RecurringFailureTests(unittest.TestCase):
    # F-09: a failure id that comes back REPEAT_LIMIT times for one step since it last passed stops the run,
    # even when it never comes back twice in a row.
    def harness(self, tmp, plan):
        """`plan` is a list of (step id, failing check name or None) in pass order; failures blame step1."""
        actions, queue = [], []
        for n, (sid, check) in enumerate(plan, start=1):
            name = 'one' if sid == 'step1' else 'two'
            actions.append({'write': {f'out/alpha/{name}.json': {'ok': True, 'n': n}}})
            queue.append({'exit': 1, 'findings': [{'owner': 'step1', 'check': check, 'reason': 'Redo'}]}
                         if check else {'exit': 0})
        workflow = two_step_workflow()
        workflow['steps'][1]['after'] = ['step1']
        return RepoHarness(tmp, workflow=workflow, actions=actions, check_queue=queue)

    def test_a_review_cycle_stops_as_repeated_on_the_third_return(self):
        cycle = [('step1', None), ('step2', 'a'), ('step1', None), ('step2', 'b')] * 2 + [('step1', None), ('step2', 'a')]
        with tempfile.TemporaryDirectory() as tmp:
            h = self.harness(tmp, cycle + [('step1', None), ('step2', 'a'), ('step1', None), ('step2', None)])
            out = []
            state = h.run(limit=20, out=out.append)
            fid = jochi.failure_id([{'owner': 'step1', 'check': 'a'}])
            self.assertEqual((state['stop_reason'], state['passes']), (f'repeated {fid}', 10))
            self.assertEqual(state['steps']['step2']['failure_counts'][fid], 3)
            self.assertEqual(out[-4:-1], [
                f'Step step2 failed with {fid} 3 times since it last passed',
                'Step step2 sent the same findings to step1 again: a',
                f"Stopped: repeated {fid} · run-001 · step step1 · loop 5 · 10 passes",
            ])

            # Resuming forgets the counts, as it forgets the back-to-back memory.
            resumed = h.run(resume=True, limit=20)
            self.assertEqual((resumed['stop_reason'], resumed['passes']), ('complete', 14))

    def test_a_repeated_stop_names_the_findings_and_a_fix_that_changed_nothing(self):
        # F-25: the stop says who sent which findings back, and that the step sent to changed no files.
        findings = [{'owner': 'step1', 'check': 'a', 'reason': 'r'}, {'owner': 'step1', 'reason': 'Too short\nmore'}]
        with tempfile.TemporaryDirectory() as tmp:
            workflow = two_step_workflow()
            workflow['steps'][1]['after'] = ['step1']
            h = RepoHarness(tmp, workflow=workflow, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}}, {'write': {'out/alpha/two.json': {'ok': True}}},
                {}, {},
            ], check_queue=[{'exit': 0}, {'exit': 1, 'findings': findings}, {'exit': 0}, {'exit': 1, 'findings': findings}])
            out = []
            state = h.run(limit=20, out=out.append)
            self.assertTrue(state['stop_reason'].startswith('repeated '), state['stop_reason'])
            self.assertEqual(out[-3], "Step step2 sent the same findings to step1 again: a, Too short "
                                      "(step1's last pass changed no files)")

    def test_a_repeated_failure_of_the_step_itself_is_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': False}}}, {'write': {'out/alpha/one.json': {'ok': False, 'n': 2}}},
            ])
            out = []
            state = h.run(limit=20, out=out.append)
            self.assertTrue(state['stop_reason'].startswith('repeated '), state['stop_reason'])
            self.assertEqual(out[-3], 'Step step1 failed with the same findings again: content')
            runner = h.runner()
            runner.state = state
            self.assertIsNone(runner.explain_repeat('no-such-failure'))

    def test_failures_that_keep_changing_run_to_the_limit(self):
        plan = []
        for check in 'abcd':
            plan += [('step1', None), ('step2', check)]
        with tempfile.TemporaryDirectory() as tmp:
            state = self.harness(tmp, plan).run(limit=4)
            self.assertEqual((state['stop_reason'], state['passes']), ('limit', 8))

    def test_the_count_restarts_when_the_step_passes(self):
        plan = []
        for review in ('b1', 'b2'):
            plan += [('step1', 'a'), ('step1', None), ('step2', review)]
        plan += [('step1', 'a'), ('step1', None), ('step2', None)]
        with tempfile.TemporaryDirectory() as tmp:
            state = self.harness(tmp, plan).run(limit=20)
            self.assertEqual((state['stop_reason'], state['passes']), ('complete', 9))
            self.assertEqual(state['steps']['step1']['failure_counts'], {})

    def test_a_run_saved_without_failure_counts_resumes(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = self.harness(tmp, [('step1', None), ('step2', None)])
            h.run(limit=10, pause_after=1)
            saved = h.state()
            for entry in saved['steps'].values():
                del entry['failure_counts']
            (h.root / '.jochi/state.json').write_text(json.dumps(saved, indent=2), encoding='utf-8')
            h.git('commit', '-qam', 'state saved before failure_counts')
            resumed = h.run(resume=True, limit=10, manual_subjects=('state saved before failure_counts',))
            self.assertEqual(resumed['stop_reason'], 'complete')
            self.assertEqual(resumed['steps']['step2']['failure_counts'], {})


class ReturnToStartBranchTests(unittest.TestCase):
    # F-18: a run records where it started, says how to get back, and no new run starts on a run branch.
    ACTIONS = [{'write': {'out/alpha/one.json': {'ok': True}}}, {'write': {'out/alpha/two.json': {'ok': True}}}]

    def test_the_final_line_says_how_to_return_and_a_new_run_from_the_run_branch_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=self.ACTIONS)
            h.git('switch', '-q', '-c', 'feature/start')
            out = []
            state = h.run(limit=5, out=out.append)
            self.assertEqual((state['stop_reason'], state['start_ref']), ('complete', ['feature/start']))
            self.assertEqual(out[-1], 'On branch jochi/run-001. To return: git switch feature/start')
            self.assertEqual(h.git('branch', '--show-current').strip(), 'jochi/run-001')

            h.script(self.ACTIONS * 2)  # the stub picks actions by call number
            with self.assertRaises(jochi.Stop) as caught:
                h.run(limit=5)
            self.assertEqual(str(caught.exception), (
                'On run branch jochi/run-001. Switch back to the branch you started from '
                '(git switch feature/start) before starting a new run.'
            ))
            self.assertEqual(h.git('branch', '--show-current').strip(), 'jochi/run-001')
            self.assertEqual(h.git('branch', '--list', 'jochi/run-002').strip(), '')
            self.assertEqual(h.calls()[2:], [])

            h.git('switch', '-q', 'feature/start')
            again = h.run(limit=5)
            self.assertEqual((again['run_id'], again['stop_reason']), ('run-002', 'complete'))

    def test_a_detached_start_is_returned_to_by_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=self.ACTIONS)
            h.git('switch', '-q', '--detach', 'HEAD')
            out = []
            state = h.run(limit=5, out=out.append)
            self.assertEqual(state['start_ref'], ['--detach', h.base_sha])
            self.assertEqual(out[-1], f'On branch jochi/run-001. To return: git switch --detach {h.base_sha}')

    def test_a_resume_keeps_the_original_start_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=self.ACTIONS)
            start = h.git('branch', '--show-current').strip()
            h.run(limit=10, pause_after=1)
            h.git('switch', '-q', '-c', 'scratch')
            out = []
            resumed = h.run(resume=True, limit=5, out=out.append)
            self.assertEqual(resumed['start_ref'], [start])
            self.assertEqual(out[-1], f'On branch jochi/run-001. To return: git switch {start}')

    def test_resume_from_another_branch_names_the_run_branches_to_resume_from(self):
        # F-18 gap: state lives only on the run branch, so --resume elsewhere finds no run.
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=self.ACTIONS * 2)
            start = h.git('branch', '--show-current').strip()
            h.run(limit=10, pause_after=1)
            h.git('switch', '-q', start)
            with self.assertRaises(jochi.Stop) as caught:
                h.run(resume=True, limit=5)
            self.assertEqual(str(caught.exception), (
                'No unfinished run to resume on this branch. Run state is kept on the run branch: '
                'jochi/run-001. Switch to it (git switch jochi/run-001) and resume there.'
            ))
            self.assertEqual(h.git('branch', '--show-current').strip(), start)

            # A completed run is not offered; a broken state on a run branch still is.
            h.git('switch', '-q', 'jochi/run-001')
            h.run(resume=True, limit=5)
            h.git('switch', '-q', '-c', 'jochi/broken', start)
            (h.root / '.jochi').mkdir()
            (h.root / '.jochi/state.json').write_text('{not json', encoding='utf-8')
            h.git('add', '.jochi/state.json')
            h.git('commit', '-qm', 'broken state')
            h.git('switch', '-q', start)
            with self.assertRaisesRegex(jochi.Stop, r'kept on the run branch: jochi/broken\. Switch to it'):
                h.run(resume=True, limit=5)

            h.git('branch', '-q', '-D', 'jochi/broken')
            h.git('switch', '-q', '-c', 'jochi/run-002')
            h.git('switch', '-q', start)
            with self.assertRaises(jochi.Stop) as caught:
                h.run(resume=True, limit=5)
            self.assertEqual(str(caught.exception), 'No unfinished run to resume')

    def test_a_run_saved_without_a_start_branch_resumes(self):
        # Runs saved before F-18 have no start_ref: one resumed from another branch learns it from there;
        # one resumed on the run branch prints no return hint rather than a wrong one.
        for resume_from in ('scratch', 'jochi/run-001'):
            with self.subTest(resume_from=resume_from), tempfile.TemporaryDirectory() as tmp:
                h = RepoHarness(tmp, actions=self.ACTIONS)
                h.run(limit=10, pause_after=1)
                saved = h.state()
                del saved['start_ref']
                (h.root / '.jochi/state.json').write_text(json.dumps(saved, indent=2), encoding='utf-8')
                h.git('commit', '-qam', 'state saved before start_ref')
                if resume_from == 'scratch':
                    h.git('switch', '-q', '-c', 'scratch')
                out = []
                resumed = h.run(resume=True, limit=5, out=out.append, manual_subjects=('state saved before start_ref',))
                self.assertEqual(resumed['stop_reason'], 'complete')
                if resume_from == 'scratch':
                    self.assertEqual(resumed['start_ref'], ['scratch'])
                    self.assertEqual(out[-1], 'On branch jochi/run-001. To return: git switch scratch')
                else:
                    self.assertNotIn('start_ref', resumed)
                    self.assertTrue(out[-1].startswith('Stopped: complete'))


if __name__ == '__main__':
    unittest.main()
