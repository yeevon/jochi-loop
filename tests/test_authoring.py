"""Workflow authoring aids: checks in the dry run (F-05) and named write groups (F-06)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from jochi import runner as jochi
from tests.harness import TOOLS_JOCHI_LOOP, RepoHarness, two_step_workflow

PY = sys.executable


class DryRunChecksTests(unittest.TestCase):
    # F-05: `--dry-run --run-checks` runs each check once, undoes its writes, and reports contract problems.
    def dry(self, h, **options):
        with patch.dict(os.environ, h.env()):
            runner = h.runner(**options)
            return runner.dry_run(run_checks=True), runner.check_problems

    def test_results_are_listed_per_step_and_contract_problems_are_counted(self):
        cases = [
            ('clean', [{'exit': 0}, {'exit': 1, 'findings': [
                {'owner': 'step2', 'check': 'a', 'reason': 'r'}, {'owner': 'tool', 'check': 'b', 'reason': 'r'},
                {'owner': 'step1', 'check': 'c', 'reason': 'r'},
            ]}], ['  step1: exit 0', '  step2: exit 1 · 3 finding(s) · owners: step2, step2 (tool), step1'], 0),
            ('crash', [{'exit': 1, 'raw_stdout': 'Traceback: boom'}, {'exit': 0}],
             ['  step1: problem · check-output: '], 1),
            ('downstream owner', [{'exit': 1, 'findings': [{'owner': 'step2', 'reason': 'r'}]}, {'exit': 0}],
             ["  step1: problem · invalid owner(s) 'step2' (allowed step ids: step1); a real run would halt with check contract"], 1),
        ]
        for label, queue, expected, problems in cases:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                workflow = two_step_workflow()
                workflow['steps'][1]['after'] = ['step1']
                h = RepoHarness(tmp, workflow=workflow, check_queue=queue)
                text, count = self.dry(h)
                lines = text.splitlines()
                self.assertIn('Checks (each run once on the current tree; their file changes are undone):', lines)
                for line in expected:
                    self.assertTrue(any(l.startswith(line) for l in lines), (line, lines))
                self.assertEqual(lines[-1], f'Check problems: {problems}')
                self.assertEqual(count, problems)
                self.assertEqual(h.calls(), [])
                self.assertFalse((h.root / '.jochi').exists())

    def test_check_writes_are_undone_and_command_steps_are_not_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            workflow = two_step_workflow()
            workflow['steps'][0]['check'] = f'{PY} -c "import pathlib; pathlib.Path(\'receipt.txt\').write_text(\'x\')"'
            workflow['steps'][1] = {'id': 'seal', 'run': 'touch sealed.txt', 'writes': ['sealed.txt'], 'after': ['step1']}
            h = RepoHarness(tmp, workflow=workflow)
            text, count = self.dry(h)
            self.assertIn('  step1: exit 0', text)
            self.assertIn('  seal: no check (command step; its run command is not executed)', text)
            self.assertEqual(count, 0)
            self.assertFalse((h.root / 'receipt.txt').exists())
            self.assertFalse((h.root / 'sealed.txt').exists())
            self.assertEqual(h.git('status', '--porcelain'), '')

    def test_a_check_past_the_check_timeout_is_a_problem(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, check_queue=[{'sleep': 30}, {'exit': 0}])
            text, count = self.dry(h, check_timeout=1)
            self.assertIn('  step1: problem · timeout: Check command timed out after 1s', text)
            self.assertEqual(count, 1)

    def test_the_cli_exits_1_on_a_problem_and_needs_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, check_queue=[{'exit': 1, 'raw_stdout': 'boom'}, {'exit': 0}])
            env = dict(os.environ, **h.env())
            run = lambda *args: subprocess.run(
                [str(TOOLS_JOCHI_LOOP), '--param', 'item=alpha', *args], cwd=h.root, env=env,
                capture_output=True, text=True,
            )
            result = run('--dry-run', '--run-checks')
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn('Check problems: 1', result.stdout)
            alone = run('--run-checks')
            self.assertEqual(alone.returncode, 1)
            self.assertIn('--run-checks is used with --dry-run', alone.stderr)
            self.assertEqual(h.calls(), [])


class WriteGroupTests(unittest.TestCase):
    # F-06: paths shared by several steps are named once in `write_groups` and referenced as `@name`.
    def workflow(self, **changes):
        workflow = two_step_workflow()
        workflow['write_groups'] = {'shared': ['out/{item}/trail.jsonl', 'out/{item}/*.md']}
        workflow['steps'][0]['writes'] = ['out/{item}/one.json', '@shared']
        workflow['steps'][1]['writes'] = ['@shared', 'out/{item}/two.json', 'out/{item}/trail.jsonl']
        workflow.update(changes)
        return workflow

    def test_a_group_expands_in_place_with_parameters_and_without_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, workflow=self.workflow())
            preview = h.dry_run()
            self.assertIn('  writes: out/alpha/one.json, out/alpha/trail.jsonl, out/alpha/*.md', preview)
            self.assertIn('  writes: out/alpha/trail.jsonl, out/alpha/*.md, out/alpha/two.json', preview)

    def test_a_step_may_write_its_group_paths_in_a_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, workflow=self.workflow(), actions=[
                {'write': {'out/alpha/one.json': {'ok': True}, 'out/alpha/notes.md': 'n'}},
                {'write': {'out/alpha/two.json': {'ok': True}, 'out/alpha/trail.jsonl': '{}'}},
            ])
            state = h.run(limit=5)
            self.assertEqual(state['stop_reason'], 'complete')
            self.assertEqual(state['steps']['step1']['findings'], [])

    def test_bad_groups_are_refused(self):
        cases = [
            ('unknown', {'steps_writes': ['@nope']}, "names unknown write group '@nope' \\(defined: shared\\)"),
            ('unused', {'groups': {'shared': ['a'], 'spare': ['b']}}, 'Write group\\(s\\) not used by any step: spare'),
            ('nested', {'groups': {'shared': ['@other']}}, "Write group 'shared' cannot include another group"),
            ('empty', {'groups': {'shared': []}}, "Write group 'shared' must be a non-empty list"),
            ('bad name', {'groups': {'has space': ['a'], 'shared': ['b']}}, "Invalid write group name in workflow: 'has space'"),
            ('not an object', {'groups': ['a']}, "'write_groups' must be an object"),
            ('undeclared parameter', {'groups': {'shared': ['out/{nope}/x']}}, "write group 'shared'\\[0\\]"),
        ]
        for label, change, message in cases:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                workflow = self.workflow()
                if 'groups' in change:
                    workflow['write_groups'] = change['groups']
                if 'steps_writes' in change:
                    workflow['steps'][1]['writes'] = change['steps_writes']
                h = RepoHarness(tmp, workflow=workflow)
                with self.assertRaisesRegex(jochi.Stop, message):
                    h.dry_run()


if __name__ == '__main__':
    unittest.main()
