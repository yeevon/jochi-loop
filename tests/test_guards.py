"""Characterization tests that pin current runner guard behavior (Feature 03.1 Phase B)."""
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from jochi import runner as jochi
from tests.harness import CHECK_SCRIPT, RepoHarness, diamond_workflow

OK_ONE = {'out/alpha/one.json': {'ok': True}}
NOTES = ''.join(f'line {i}\n' for i in range(30))


def paths_finding(*paths):
    return {
        'owner': 'step1',
        'check': 'paths',
        'reason': 'Wrote outside writable paths: ' + ', '.join(paths),
    }


class PathEnforcementCharacterizationTests(unittest.TestCase):
    def assertClean(self, h):
        self.assertEqual(h.git('status', '--porcelain', '-uall'), '')

    def test_rename_of_protected_file_halts_and_restores_both_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'mkdir': ['out/alpha'], 'git': [['mv', 'checks/verify.py', 'out/alpha/x.json']]},
            ])
            state = h.run(limit=3)
            self.assertEqual(state['stop_reason'], 'checks modified')
            self.assertEqual(state['passes'], 1)
            self.assertEqual((h.root / 'checks/verify.py').read_text(encoding='utf-8'), CHECK_SCRIPT)
            self.assertFalse((h.root / 'out/alpha/x.json').exists())
            self.assertClean(h)

    def test_copy_entry_is_reported_through_its_modified_source(self):
        # Pinned: git only reports a copy (C) when the source is also modified, so the source is
        # restored and reported via its own entry while the copy's original-path field is skipped.
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, files={'notes.txt': NOTES}, actions=[
                {
                    'write': {'notes.txt': NOTES + 'extra\n', 'out/alpha/copy.json': NOTES, **OK_ONE},
                    'git': [['add', '-A']],
                },
            ])
            h.git('config', 'status.renames', 'copies')
            state = h.run(limit=1)
            self.assertEqual(state['steps']['step1']['findings'], [paths_finding('notes.txt')])
            self.assertEqual((h.root / 'notes.txt').read_text(encoding='utf-8'), NOTES)
            self.assertTrue((h.root / 'out/alpha/copy.json').is_file())

    def test_rename_within_writes_is_not_a_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/a.json': {'ok': False, 'error': 'not yet'}}},
                {'git': [['mv', 'out/alpha/a.json', 'out/alpha/b.json']], 'write': OK_ONE},
            ])
            state = h.run(limit=2)
            self.assertEqual(state['steps']['step1']['status'], 'passed')
            self.assertEqual(state['steps']['step1']['findings'], [])
            self.assertTrue((h.root / 'out/alpha/b.json').is_file())
            self.assertFalse((h.root / 'out/alpha/a.json').exists())

    def test_rename_from_outside_writes_into_writes_reverts_original_only(self):
        # Pinned: the original path is restored and reported; the destination inside `writes` stays.
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, files={'notes.txt': NOTES}, actions=[
                {'mkdir': ['out/alpha'], 'git': [['mv', 'notes.txt', 'out/alpha/moved.json']], 'write': OK_ONE},
            ])
            state = h.run(limit=1)
            self.assertEqual(state['steps']['step1']['findings'], [paths_finding('notes.txt')])
            self.assertEqual((h.root / 'notes.txt').read_text(encoding='utf-8'), NOTES)
            self.assertTrue((h.root / 'out/alpha/moved.json').is_file())

    def test_staged_untracked_stray_file_is_unstaged_removed_and_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {**OK_ONE, 'stray.txt': 'x'}, 'git': [['add', 'stray.txt']]},
            ])
            state = h.run(limit=1)
            self.assertEqual(state['steps']['step1']['status'], 'needs_retry')
            self.assertEqual(state['steps']['step1']['findings'][0], paths_finding('stray.txt'))
            self.assertFalse((h.root / 'stray.txt').exists())
            self.assertNotIn('stray.txt', h.git('ls-files'))

    def test_stray_directory_is_removed_without_touching_non_empty_parents(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, files={'keep/tracked.txt': 'kept\n'}, actions=[
                {'write': {**OK_ONE, 'keep/stray/deep/x.txt': 'x', 'solo/deep/a.txt': 'a'}},
            ])
            state = h.run(limit=1)
            self.assertEqual(
                state['steps']['step1']['findings'],
                [paths_finding('keep/stray/deep/x.txt', 'solo/deep/a.txt')],
            )
            self.assertFalse((h.root / 'keep/stray').exists())
            self.assertEqual((h.root / 'keep/tracked.txt').read_text(encoding='utf-8'), 'kept\n')
            self.assertFalse((h.root / 'solo').exists())
            self.assertTrue(h.root.is_dir())

    def test_nested_repository_directory_entry_is_removed_whole(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[{'write': OK_ONE, 'git': [['init', '-q', 'nested']]}])
            state = h.run(limit=1)
            self.assertEqual(state['steps']['step1']['findings'], [paths_finding('nested/')])
            self.assertFalse((h.root / 'nested').exists())

    def test_deleting_tracked_file_outside_writes_restores_and_reports_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, files={'notes.txt': NOTES}, actions=[
                {'write': OK_ONE, 'delete': ['notes.txt']},
            ])
            state = h.run(limit=1)
            self.assertEqual(state['steps']['step1']['findings'], [paths_finding('notes.txt')])
            self.assertEqual((h.root / 'notes.txt').read_text(encoding='utf-8'), NOTES)

    def test_deleting_protected_tracked_file_halts_and_restores_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[{'write': OK_ONE, 'delete': ['checks/verify.py']}])
            state = h.run(limit=3)
            self.assertEqual(state['stop_reason'], 'checks modified')
            self.assertEqual(state['passes'], 1)
            self.assertEqual((h.root / 'checks/verify.py').read_text(encoding='utf-8'), CHECK_SCRIPT)
            self.assertFalse((h.root / 'out/alpha/one.json').exists())
            self.assertClean(h)


class CheckOutputContractTests(unittest.TestCase):
    CHECK_COMMAND = f'{sys.executable} checks/verify.py step1 out/alpha/one.json'

    def run_with_check(self, entry, **options):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, check_queue=[entry])
            state = h.run(limit=1, **options)
            return state, h

    def test_id_is_normalized_to_check_and_check_wins_when_both_present(self):
        for label, item, expected_check in (
            ('id only', {'owner': 'step1', 'id': 'ident', 'reason': 'r'}, 'ident'),
            ('check only', {'owner': 'step1', 'check': 'named', 'reason': 'r'}, 'named'),
            ('both', {'owner': 'step1', 'check': 'named', 'id': 'ident', 'reason': 'r'}, 'named'),
            ('null check falls back to id', {'owner': 'step1', 'check': None, 'id': 'ident', 'reason': 'r'}, 'ident'),
        ):
            with self.subTest(label):
                state, _ = self.run_with_check({'exit': 1, 'findings': [item]})
                self.assertEqual(
                    state['steps']['step1']['findings'],
                    [{'owner': 'step1', 'reason': 'r', 'check': expected_check}],
                )

    def test_finding_without_check_or_id_is_kept_without_a_check_field(self):
        state, _ = self.run_with_check({'exit': 1, 'findings': [{'owner': 'step1', 'reason': 'r'}]})
        self.assertEqual(state['steps']['step1']['findings'], [{'owner': 'step1', 'reason': 'r'}])

    def test_invalid_findings_output_becomes_one_check_output_finding_owned_by_active_step(self):
        prefix = 'Check exited 1 with invalid findings output: '
        cases = [
            ('empty stdout', {'raw_stdout': ''}, 'stdout was empty (empty output)'),
            ('non-json', {'raw_stdout': 'oops'}, None),
            ('json object', {'raw_stdout': '{"a": 1}'}, 'expected a non-empty JSON list of findings (stdout: {"a": 1})'),
            ('empty list', {'raw_stdout': '[]'}, 'expected a non-empty JSON list of findings (stdout: [])'),
            ('non-object item', {'raw_stdout': '[1]'}, 'finding[0] is not an object (stdout: [1])'),
            ('blank owner', {'raw_stdout': '[{"owner": " ", "reason": "r"}]'}, "finding[0] 'owner' must be a non-empty string when present"),
            ('non-string owner', {'raw_stdout': '[{"owner": 5, "reason": "r"}]'}, "finding[0] 'owner' must be a non-empty string when present"),
            ('missing reason', {'raw_stdout': '[{"owner": "step1"}]'}, "finding[0] missing non-empty 'reason'"),
            ('blank reason', {'raw_stdout': '[{"owner": "step1", "reason": ""}]'}, "finding[0] missing non-empty 'reason'"),
            ('non-string check', {'raw_stdout': '[{"owner": "step1", "reason": "r", "check": 5}]'}, "finding[0] 'check' must be a non-empty string"),
            ('blank check', {'raw_stdout': '[{"owner": "step1", "reason": "r", "check": " "}]'}, "finding[0] 'check' must be a non-empty string"),
            ('non-string id', {'raw_stdout': '[{"owner": "step1", "reason": "r", "id": 5}]'}, "finding[0] 'id' must be a non-empty string"),
            ('blank id', {'raw_stdout': '[{"owner": "step1", "reason": "r", "id": ""}]'}, "finding[0] 'id' must be a non-empty string"),
            ('second item invalid', {'raw_stdout': '[{"owner": "step1", "reason": "r"}, 2]'}, 'finding[1] is not an object'),
        ]
        for label, entry, message in cases:
            with self.subTest(label):
                state, _ = self.run_with_check(dict(entry, exit=1, stderr='err text'))
                findings = state['steps']['step1']['findings']
                self.assertEqual(len(findings), 1)
                self.assertEqual(findings[0]['owner'], 'step1')
                self.assertEqual(findings[0]['check'], 'check-output')
                reason = findings[0]['reason']
                self.assertTrue(reason.startswith(prefix), reason)
                self.assertIn('stderr: err text', reason)
                if message is None:
                    self.assertIn('invalid JSON:', reason)
                    self.assertIn('stdout: oops', reason)
                elif label == 'empty stdout':
                    self.assertEqual(reason, prefix + 'stdout was empty (stderr: err text)')
                else:
                    self.assertIn(message.split(' (stdout')[0], reason)

    def test_exit_zero_is_a_pass_even_when_findings_are_printed(self):
        state, _ = self.run_with_check({
            'exit': 0,
            'findings': [{'owner': 'step1', 'check': 'c', 'reason': 'printed but ignored'}],
        })
        self.assertEqual(state['steps']['step1']['status'], 'passed')
        self.assertEqual(state['steps']['step1']['findings'], [])
        self.assertEqual(state['step_id'], 'step2')

    def test_long_output_snippets_are_truncated_to_400_characters(self):
        state, _ = self.run_with_check({'exit': 1, 'raw_stdout': 'x' * 1000})
        reason = state['steps']['step1']['findings'][0]['reason']
        self.assertIn('stdout: ' + 'x' * 400 + ')', reason)

    def test_check_timeout_records_one_timeout_finding(self):
        out = []
        # The runner's check run is bounded by the check timeout, not the agent session timeout.
        state, _ = self.run_with_check({'exit': 0, 'sleep': 3}, check_timeout=1, timeout=30, out=out.append)
        self.assertEqual(state['steps']['step1']['findings'], [{
            'owner': 'step1',
            'check': 'timeout',
            'reason': f'Check command timed out after 1s: {self.CHECK_COMMAND}',
        }])
        self.assertEqual(state['steps']['step1']['status'], 'needs_retry')


class AgentMessageAndTimeoutTests(unittest.TestCase):
    def run_agent(self, action, agent, **options):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[action])
            state = h.run(limit=1, agent=agent, **options)
            message = (h.root / '.jochi/runs/run-001/pass-01.md').read_text(encoding='utf-8')
            return state, message

    def test_agent_timeout_keeps_partial_message_file(self):
        out = []
        _, message = self.run_agent({'message': 'partial notes\n', 'sleep': 3}, 'stdin_file', timeout=1, out=out.append)
        self.assertEqual(message, 'partial notes\n')
        self.assertIn('Pass 1 (step1) timed out after 1s', out)

    def test_agent_timeout_without_message_file_records_no_final_message(self):
        _, message = self.run_agent({'message': None, 'sleep': 3}, 'stdin_file', timeout=1)
        self.assertEqual(message, 'No final message.\n')

    def test_agent_timeout_keeps_partial_stdout(self):
        _, message = self.run_agent({'message': 'partial out\n', 'sleep': 3}, 'stdin_stdout', timeout=1)
        self.assertEqual(message, 'partial out\n')

    def test_agent_with_no_output_at_all_records_no_final_message(self):
        for agent in ('stdin_file', 'stdin_stdout'):
            with self.subTest(agent=agent):
                _, message = self.run_agent({'message': None}, agent)
                self.assertEqual(message, 'No final message.\n')

    def test_message_file_agent_without_message_falls_back_to_exit_code_and_stderr(self):
        _, message = self.run_agent({'message': None, 'stderr': 'boom', 'exit': 2}, 'stdin_file')
        self.assertEqual(message, 'No final message (agent exited 2).\n\nboom\n')

    def test_blank_message_file_falls_back_to_stdout_and_stderr_details(self):
        _, message = self.run_agent({'message': '   \n', 'stderr': 'warn'}, 'stdin_file')
        self.assertEqual(message, 'No final message (agent exited 0).\n\nwarn\n')

    def test_agent_exit_code_is_not_authoritative_when_check_passes(self):
        state, _ = self.run_agent({'write': OK_ONE, 'exit': 3}, 'stdin_file')
        self.assertEqual(state['steps']['step1']['status'], 'passed')
        self.assertEqual(state['steps']['step1']['attempt_history'][0]['exit_code'], 0)


class LaunchFailureTests(unittest.TestCase):
    def test_agent_executable_removed_after_validation_stops_with_a_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp)
            with patch.dict(os.environ, h.env()):
                runner = h.runner(agent='stdin_stdout')
                runner.start()
                (h.bin / 'stub-agent').unlink()
                with self.assertRaisesRegex(jochi.Stop, "Agent executable not found for 'stdin_stdout': stub-agent"):
                    runner.one_pass()

    def test_agent_cwd_removed_after_validation_stops_with_a_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp)
            config = json.loads((h.root / 'agents.json').read_text(encoding='utf-8'))
            config['agents']['stdin_stdout']['cwd'] = str(Path(tmp) / 'agent-cwd')
            custom = Path(tmp) / 'custom-agents.json'
            custom.write_text(json.dumps(config), encoding='utf-8')
            (Path(tmp) / 'agent-cwd').mkdir()
            with patch.dict(os.environ, h.env()):
                runner = h.runner(agent='stdin_stdout', agents=str(custom))
                runner.start()
                (Path(tmp) / 'agent-cwd').rmdir()
                with self.assertRaisesRegex(jochi.Stop, "Agent 'stdin_stdout' working directory 'cwd' not found"):
                    runner.one_pass()


class BlockerAndStopRuleTests(unittest.TestCase):
    VALID_BLOCKER = {'owner': 'step1', 'reason': 'Input missing', 'evidence': ['looked at prompts/step1.md']}

    def test_invalid_blockers_are_reverted_with_a_blocked_finding_and_the_run_continues(self):
        valid = self.VALID_BLOCKER
        cases = [
            ('invalid json', '{not json', None),
            ('non-object root', '[1, 2]', 'root must be a JSON object'),
            ('missing owner', {k: v for k, v in valid.items() if k != 'owner'}, "missing non-empty 'owner'"),
            ('blank owner', dict(valid, owner='  '), "missing non-empty 'owner'"),
            ('missing reason', {k: v for k, v in valid.items() if k != 'reason'}, "missing non-empty 'reason'"),
            ('blank reason', dict(valid, reason=''), "missing non-empty 'reason'"),
            ('missing evidence', {k: v for k, v in valid.items() if k != 'evidence'}, "missing non-empty 'evidence' list of strings"),
            ('empty evidence', dict(valid, evidence=[]), "missing non-empty 'evidence' list of strings"),
            ('non-string evidence item', dict(valid, evidence=['ok', 5]), "missing non-empty 'evidence' list of strings"),
            ('blank evidence item', dict(valid, evidence=['ok', ' ']), "missing non-empty 'evidence' list of strings"),
        ]
        for label, blocker, problem in cases:
            with self.subTest(label):
                with tempfile.TemporaryDirectory() as tmp:
                    h = RepoHarness(tmp, actions=[{'write': {**OK_ONE, 'blocked.json': blocker}}])
                    state = h.run(limit=1)
                    self.assertEqual(state['stop_reason'], 'limit')
                    self.assertFalse((h.root / 'blocked.json').exists())
                    findings = state['steps']['step1']['findings']
                    self.assertEqual(len(findings), 1)
                    self.assertEqual(findings[0]['owner'], 'step1')
                    self.assertEqual(findings[0]['check'], 'blocked')
                    self.assertTrue(findings[0]['reason'].startswith('Invalid blocked.json ('), findings[0]['reason'])
                    self.assertIn(
                        problem or 'Expecting property name',
                        findings[0]['reason'],
                    )

    def test_valid_blocked_json_already_committed_still_costs_one_pass_then_stops_blocked(self):
        # Pinned: a blocker present before a fresh run does not prevent the first agent pass;
        # the run stops 'blocked' after that pass. Resume refuses earlier (see resume guards).
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, files={'blocked.json': json.dumps(self.VALID_BLOCKER)}, actions=[{}])
            state = h.run(limit=5)
            self.assertEqual(state['stop_reason'], 'blocked')
            self.assertEqual(state['passes'], 1)
            self.assertEqual(len(h.calls()), 1)
            self.assertTrue((h.root / 'blocked.json').is_file())

    def test_two_tainted_passes_with_the_same_self_failure_stop_repeated(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[{'write': {'stray.txt': 'one'}}, {'write': {'stray.txt': 'two'}}])
            state = h.run(limit=10)
            expected = jochi.failure_id([
                {'owner': 'step1', 'check': 'paths', 'reason': 'x'},
                {'owner': 'step1', 'check': 'exists', 'reason': 'y'},
            ])
            self.assertEqual(state['stop_reason'], 'repeated ' + expected)
            self.assertEqual(state['passes'], 2)

    def test_cross_step_pass_stops_on_repeated_self_failure_when_upstream_failure_changes(self):
        def finding(owner, check):
            return {'owner': owner, 'check': check, 'reason': f'{check} failed'}

        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, workflow=diamond_workflow(), check_queue=[
                {'exit': 0},
                {'exit': 1, 'findings': [finding('roster', 'r1'), finding('step_a', 's')]},
                {'exit': 0},
                {'exit': 1, 'findings': [finding('roster', 'r2'), finding('step_a', 's')]},
            ])
            state = h.run(limit=10)
            self.assertEqual(h.called_steps(), ['roster', 'step_a', 'roster', 'step_a'])
            self.assertEqual(state['stop_reason'], 'repeated ' + jochi.failure_id([finding('step_a', 's')]))

    def test_limit_below_one_is_rejected(self):
        for limit in (0, -3):
            with self.subTest(limit=limit):
                with self.assertRaisesRegex(jochi.Stop, 'Pass limit must be at least 1'):
                    jochi.Runner(Path('.'), limit=limit)

    def test_max_workers_below_one_is_rejected(self):
        for workers in (0, -1):
            with self.subTest(workers=workers):
                with self.assertRaisesRegex(jochi.Stop, 'Max workers must be at least 1'):
                    jochi.Runner(Path('.'), max_workers=workers)

    def test_overlapping_writes_between_concurrent_steps_stop_only_above_one_worker(self):
        workflow = diamond_workflow()
        for step in workflow['steps']:
            if step['id'] in ('step_a', 'step_b'):
                step['writes'] = ['out/{topic}/*.json']
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, workflow=workflow)
            with patch.dict(os.environ, h.env()):
                with self.assertRaisesRegex(jochi.Stop, r"'step_a' and 'step_b'.*out/lantern/\*\.json"):
                    h.runner(max_workers=2).dry_run()
                with self.assertRaisesRegex(jochi.Stop, r"'step_a' and 'step_b'"):
                    h.runner(max_workers=2).run()
                self.assertFalse((h.root / '.jochi').exists())
                self.assertEqual(h.git('branch', '--list', 'jochi/*').strip(), '')
                self.assertIn('Max workers: 1', h.runner(max_workers=1).dry_run())

    def test_dry_run_previews_max_workers_and_concurrent_groups(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, workflow=diamond_workflow())
            with patch.dict(os.environ, h.env()):
                preview = h.runner(max_workers=2).dry_run()
        self.assertIn('Max workers: 2', preview)
        self.assertIn('Concurrent: step_a, step_b', preview)
        self.assertNotIn('Concurrent: roster', preview)

    def test_one_pass_after_completion_does_nothing(self):
        # Pinned: the early return does not call save(), invoke an agent, or commit.
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': OK_ONE},
                {'write': {'out/alpha/two.json': {'ok': True}}},
            ])
            with patch.dict(os.environ, h.env()):
                runner = h.runner()
                final = runner.run()
                head, calls, saved = h.git('rev-parse', 'HEAD'), len(h.calls()), h.state()
                runner.one_pass()
            self.assertEqual(final['stop_reason'], 'complete')
            self.assertEqual(runner.state['stop_reason'], 'complete')
            self.assertEqual(runner.state['passes'], 2)
            self.assertEqual(len(h.calls()), calls)
            self.assertEqual(h.git('rev-parse', 'HEAD'), head)
            self.assertEqual(h.state(), saved)
            h.assert_runner_commits(h.state(), base=h.base_sha)


STATE_PATH = '.jochi/state.json'


def invalid(message):
    return f'Invalid state file {STATE_PATH}: {message}'


class ResumeGuardTests(unittest.TestCase):
    def unfinished_diamond(self, tmp, passes=1, **kwargs):
        h = RepoHarness(tmp, workflow=diamond_workflow(), actions=[
            {'write': {'out/lantern/roster.json': {'ok': True}}},
        ], **kwargs)
        return h, h.run(limit=10, pause_after=passes)

    def commit_state(self, h, content):
        text = content if isinstance(content, str) else json.dumps(content, indent=2)
        (h.root / STATE_PATH).parent.mkdir(exist_ok=True)
        (h.root / STATE_PATH).write_text(text, encoding='utf-8')
        h.git('add', STATE_PATH)
        h.git('commit', '-q', '-m', 'state fixture')

    def assertResumeStops(self, h, message, **options):
        with self.assertRaises(jochi.Stop) as caught:
            h.run(resume=True, limit=5, **options)
        self.assertEqual(str(caught.exception), message)

    def test_blocker_removed_on_current_branch_but_present_on_run_branch_is_caught_after_the_switch(self):
        blocker = {'owner': 'step1', 'reason': 'Needs a decision', 'evidence': ['read the prompt']}
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[{'write': {'blocked.json': blocker}}])
            state = h.run(limit=5)
            self.assertEqual(state['stop_reason'], 'blocked')
            h.git('switch', '-q', '-c', 'scratch')
            h.git('rm', '-q', 'blocked.json')
            h.git('commit', '-q', '-m', 'drop blocker on scratch')
            with self.assertRaisesRegex(jochi.Stop, 'remove blocked.json'):
                h.run(resume=True, limit=5)
            self.assertEqual(len(h.calls()), 1)
            # Pinned: the guard fires after the branch switch, so the run branch is now checked out.
            self.assertEqual(h.git('branch', '--show-current').strip(), 'jochi/run-001')

    def test_resume_without_any_state_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp)
            self.assertResumeStops(h, 'No unfinished run to resume')
            self.assertEqual(h.calls(), [])

    def test_unreadable_or_non_object_state_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp)
            self.commit_state(h, '{not json')
            with self.assertRaisesRegex(jochi.Stop, rf'^Unreadable state file {STATE_PATH}: '):
                h.run(resume=True, limit=5)
            self.commit_state(h, '[1]')
            self.assertResumeStops(h, invalid('root must be a JSON object'))
            self.assertEqual(h.calls(), [])

    def test_empty_state_file_content_counts_as_no_run(self):
        # Pinned: an empty JSON object or list is falsy, so it reads as "nothing to resume".
        for content in ('{}', '[]'):
            with self.subTest(content=content):
                with tempfile.TemporaryDirectory() as tmp:
                    h = RepoHarness(tmp)
                    self.commit_state(h, content)
                    self.assertResumeStops(h, 'No unfinished run to resume')

    def test_completed_run_and_reached_pass_limit_are_refused_without_switching_branches(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': False}}}, {'write': OK_ONE},
                {'write': {'out/alpha/two.json': {'ok': True}}},
            ])
            self.assertEqual(h.run(limit=1)['stop_reason'], 'limit')
            h.git('switch', '-q', '-c', 'scratch')
            with self.assertRaises(jochi.Stop) as caught:
                h.run(resume=True, limit=1)
            self.assertEqual(
                str(caught.exception), 'Run run-001 already reached pass limit: step step1 has 1 passes (limit 1)'
            )
            self.assertEqual(h.git('branch', '--show-current').strip(), 'scratch')
            h.git('switch', '-q', 'jochi/run-001')
            h.run(resume=True, limit=5)
            h.git('switch', '-q', '-c', 'scratch2')
            self.assertResumeStops(h, 'Run run-001 is already complete')
            self.assertEqual(h.git('branch', '--show-current').strip(), 'scratch2')

    def test_deleted_run_branch_fails_with_a_git_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            h, _ = self.unfinished_diamond(tmp)
            h.git('switch', '-q', '-c', 'scratch')
            h.git('branch', '-D', 'jochi/run-001')
            with self.assertRaisesRegex(jochi.Stop, r'^git failed: switch -q jochi/run-001'):
                h.run(resume=True, limit=5)

    def test_state_file_validation_errors_use_exact_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            h, base = self.unfinished_diamond(tmp)
            record = {'pass': 1, 'agent': 'stdin_file', 'exit_code': 0, 'outcome': 'pass'}
            finding = {'owner': 'step_a', 'reason': 'r'}

            def step(sid, **changes):
                def mutate(state):
                    state['steps'][sid].update(changes)
                return mutate

            def drop_step_key(sid, key):
                def mutate(state):
                    del state['steps'][sid][key]
                return mutate

            def set_top(**changes):
                return lambda state: state.update(changes)

            def drop_top(key):
                return lambda state: state.pop(key)

            def all_passed(state):
                for entry in state['steps'].values():
                    entry['status'] = 'passed'

            sa = "steps['step_a']"
            cases = [
                ('passes negative', set_top(passes=-1), invalid("'passes' must be a non-negative integer")),
                ('passes bool', set_top(passes=True), invalid("'passes' must be a non-negative integer")),
                ('passes not int', set_top(passes='1'), invalid("'passes' must be a non-negative integer")),
                ('blank run_id', set_top(run_id=' '), invalid("'run_id' must be a non-empty string")),
                ('blank branch', set_top(branch=''), invalid("'branch' must be a non-empty string")),
                ('step not object', step_replace('step_a', 'x'), invalid("step 'step_a' state must be an object")),
                ('findings not list', step('step_a', findings='x'), invalid(f'{sa}.findings must be a list')),
                ('finding not object', step('step_a', findings=[1]), invalid(f'{sa}.findings[0] must be an object')),
                ('finding missing owner', step('step_a', findings=[{'reason': 'r'}]),
                 invalid(f"{sa}.findings[0] missing non-empty 'owner'")),
                ('finding wrong owner', step('step_a', findings=[{'owner': 'step_b', 'reason': 'r'}]),
                 invalid(f"{sa}.findings[0] owner 'step_b' does not match step 'step_a'")),
                ('finding missing reason', step('step_a', findings=[{'owner': 'step_a'}]),
                 invalid(f"{sa}.findings[0] missing non-empty 'reason'")),
                ('finding blank check', step('step_a', findings=[dict(finding, check=' ')]),
                 invalid(f"{sa}.findings[0] 'check' must be a non-empty string")),
                ('retrigger_findings not list', step('step_a', retrigger_findings={}),
                 invalid(f'{sa}.retrigger_findings must be a list')),
                ('retrigger finding wrong owner', step('step_a', retrigger_findings=[{'owner': 'x', 'reason': 'r'}]),
                 invalid(f"{sa}.retrigger_findings[0] owner 'x' does not match step 'step_a'")),
                ('attempt_history not list', step('step_a', attempt_history={}),
                 invalid(f'{sa}.attempt_history must be a list')),
                ('attempt not object', step('step_a', attempt_history=['x']),
                 invalid(f'{sa}.attempt_history[0] must be an object')),
                ('attempt bad pass', step('step_a', attempt_history=[dict(record, **{'pass': 0})]),
                 invalid(f'{sa}.attempt_history[0].pass must be an int >= 1')),
                ('attempt bool pass', step('step_a', attempt_history=[dict(record, **{'pass': True})]),
                 invalid(f'{sa}.attempt_history[0].pass must be an int >= 1')),
                ('attempt bad agent', step('step_a', attempt_history=[dict(record, agent='')]),
                 invalid(f'{sa}.attempt_history[0].agent must be non-empty')),
                ('attempt bad exit_code', step('step_a', attempt_history=[dict(record, exit_code='0')]),
                 invalid(f'{sa}.attempt_history[0].exit_code must be an int')),
                ('attempt bad outcome', step('step_a', attempt_history=[dict(record, outcome=' ')]),
                 invalid(f'{sa}.attempt_history[0].outcome must be non-empty')),
                ('missing last_failure', drop_step_key('step_a', 'last_failure'),
                 invalid(f"{sa} missing 'last_failure'")),
                ('blank last_failure', step('step_a', last_failure=' '),
                 invalid(f'{sa}.last_failure must be null or non-empty string')),
                ('retrigger_failures not object', step('step_a', retrigger_failures=[]),
                 invalid(f'{sa}.retrigger_failures must be an object')),
                ('blank retrigger fid', step('roster', retrigger_failures={'step_a': ' '}),
                 invalid("steps['roster'].retrigger_failures['step_a'] must be a non-empty string")),
                ('all passed but unfinished', all_passed,
                 f'Inconsistent DAG state in {STATE_PATH}: all steps are passed on an unfinished run'),
                ('missing workflow', drop_top('workflow'), 'Invalid state file: missing workflow or params'),
                ('missing params', drop_top('params'), 'Invalid state file: missing workflow or params'),
                ('failure_counts not an object', step('roster', failure_counts=[]),
                 invalid("steps['roster'].failure_counts must map failure ids to counts >= 1")),
                ('failure count zero', step('roster', failure_counts={'abc': 0}),
                 invalid("steps['roster'].failure_counts must map failure ids to counts >= 1")),
                ('failure count bool', step('roster', failure_counts={'abc': True}),
                 invalid("steps['roster'].failure_counts must map failure ids to counts >= 1")),
                ('failure count blank id', step('roster', failure_counts={' ': 1}),
                 invalid("steps['roster'].failure_counts must map failure ids to counts >= 1")),
                ('start_ref not a list', set_top(start_ref='main'), invalid("'start_ref' must be a non-empty list of strings")),
                ('start_ref empty', set_top(start_ref=[]), invalid("'start_ref' must be a non-empty list of strings")),
                ('start_ref blank arg', set_top(start_ref=['']), invalid("'start_ref' must be a non-empty list of strings")),
            ]
            for label, mutate, message in cases:
                with self.subTest(label):
                    bad = copy.deepcopy(base)
                    mutate(bad)
                    self.commit_state(h, bad)
                    self.assertResumeStops(h, message)
            self.assertEqual(len(h.calls()), 1)

    def test_saved_agent_missing_from_current_agents_falls_back_to_default_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, workflow=diamond_workflow(), actions=[
                {'write': {'out/lantern/roster.json': {'ok': True}}},
                {'write': {'out/lantern/part_a.json': {'ok': True}}},
            ])
            first = h.run(agent='arg_stdout', limit=1)
            self.assertEqual(first['agent'], 'arg_stdout')
            agents_path = h.root / 'agents.json'
            config = json.loads(agents_path.read_text(encoding='utf-8'))
            config['agents'] = {'stdin_file': config['agents']['stdin_file']}
            agents_path.write_text(json.dumps(config), encoding='utf-8')
            h.git('add', 'agents.json')
            h.git('commit', '-q', '-m', 'drop agents')
            resumed = h.run(resume=True, limit=2, manual_subjects=('drop agents',))
            self.assertEqual(resumed['agent'], 'stdin_file')

    def test_blank_agent_name_is_rejected_on_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            h, _ = self.unfinished_diamond(tmp)
            self.assertResumeStops(h, 'Agent name must be a non-empty string', agent='')


def step_replace(sid, value):
    def mutate(state):
        state['steps'][sid] = value
    return mutate


if __name__ == '__main__':
    unittest.main()
