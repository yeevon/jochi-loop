"""Characterization tests that pin current runner guard behavior (Feature 03.1 Phase B)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from ralph import runner as ralph
from tests.harness import CHECK_SCRIPT, RepoHarness, diamond_workflow

OK_ONE = {'out/alpha/one.json': {'ok': True}}
NOTES = ''.join(f'line {i}\n' for i in range(30))


def paths_finding(*paths):
    return {
        'owner': 'step1',
        'check': 'paths',
        'reason': 'Wrote outside writable paths: ' + ', '.join(paths),
    }


class ChangedPathsTests(unittest.TestCase):
    def repo(self, tmp):
        root = Path(tmp)
        subprocess.run(['git', '-C', str(root), 'init', '-q'], check=True)
        for key, value in (('user.name', 'test'), ('user.email', 'test@example.invalid')):
            subprocess.run(['git', '-C', str(root), 'config', key, value], check=True)
        (root / 'notes.txt').write_text(NOTES, encoding='utf-8')
        subprocess.run(['git', '-C', str(root), 'add', '-A'], check=True)
        subprocess.run(['git', '-C', str(root), 'commit', '-q', '-m', 'initial'], check=True)
        return root, ralph.Runner(root, out=lambda _: None)

    def test_rename_reports_original_and_new_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, runner = self.repo(tmp)
            subprocess.run(['git', '-C', str(root), 'mv', 'notes.txt', 'moved.txt'], check=True)
            self.assertEqual(runner.changed(), ['moved.txt', 'notes.txt'])

    def test_copy_entry_reports_new_path_and_modified_source_once(self):
        # Pinned: git only reports a copy (C) when the source is also modified, so the source
        # shows up through its own entry and the copy's original-path field is skipped.
        with tempfile.TemporaryDirectory() as tmp:
            root, runner = self.repo(tmp)
            subprocess.run(['git', '-C', str(root), 'config', 'status.renames', 'copies'], check=True)
            (root / 'copy.txt').write_text(NOTES, encoding='utf-8')
            (root / 'notes.txt').write_text(NOTES + 'extra\n', encoding='utf-8')
            subprocess.run(['git', '-C', str(root), 'add', '-A'], check=True)
            porcelain = runner.git('status', '--porcelain=v1')
            self.assertIn('C  notes.txt -> copy.txt', porcelain)
            self.assertEqual(runner.changed(), ['copy.txt', 'notes.txt'])

    def test_clean_tree_reports_nothing_and_untracked_files_are_listed_individually(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, runner = self.repo(tmp)
            self.assertEqual(runner.changed(), [])
            (root / 'dir/deep').mkdir(parents=True)
            (root / 'dir/deep/a.txt').write_text('a', encoding='utf-8')
            self.assertEqual(runner.changed(), ['dir/deep/a.txt'])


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
            ('missing owner', {'raw_stdout': '[{"reason": "r"}]'}, "finding[0] missing non-empty 'owner'"),
            ('blank owner', {'raw_stdout': '[{"owner": " ", "reason": "r"}]'}, "finding[0] missing non-empty 'owner'"),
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
        state, _ = self.run_with_check({'exit': 0, 'sleep': 3}, timeout=1, out=out.append)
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
            message = (h.root / '.ralph/runs/run-001/pass-01.md').read_text(encoding='utf-8')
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
            expected = ralph.failure_id([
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
            self.assertEqual(state['stop_reason'], 'repeated ' + ralph.failure_id([finding('step_a', 's')]))

    def test_limit_below_one_is_rejected(self):
        for limit in (0, -3):
            with self.subTest(limit=limit):
                with self.assertRaisesRegex(ralph.Stop, 'Pass limit must be at least 1'):
                    ralph.Runner(Path('.'), limit=limit)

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


if __name__ == '__main__':
    unittest.main()
