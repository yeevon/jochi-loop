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



def shared_prompt_workflow():
    """Two steps that share one prompt file and differ only by their `vars`."""
    def step(part, after):
        return {
            'id': f'part-{part}', 'prompt': 'prompts/part.md', 'vars': {'part': part}, 'after': after,
            'writes': ['out/{item}/part-{part}.json'],
            'check': f'{PY} checks/verify.py part-{{part}} out/{{item}}/part-{{part}}.json',
        }
    return {'parameters': ['item'], 'protected': two_step_workflow()['protected'],
            'steps': [step('1', []), step('2', ['part-1'])]}


SHARED_PROMPT = {'prompts/part.md': 'Write out/{item}/part-{part}.json for part {part}; leave {other} as is.\n'
                                     'Example: {"ok": true}\n'}
UNKNOWN_WARNING = ('  warning: the prompt file leaves {other} as written '
                   '(not a parameter, computed parameter, or var of this step)')


class StepVarsTests(unittest.TestCase):
    # F-03: steps that share a prompt file get their own values from `vars`, used like parameters.
    def test_each_step_resolves_its_own_values_in_prompt_writes_and_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, workflow=shared_prompt_workflow(), files=SHARED_PROMPT, actions=[
                {'write': {'out/alpha/part-1.json': {'ok': True}}},
                {'write': {'out/alpha/part-2.json': {'ok': True}}},
            ])
            preview = h.dry_run()
            # F-24: a placeholder the step does not define is a warning; JSON braces are not placeholders.
            self.assertIn(f'  vars: part=2\n  prompt: prompts/part.md\n{UNKNOWN_WARNING}\n'
                          '  writes: out/alpha/part-2.json\n'
                          f'  check: {PY} checks/verify.py part-2 out/alpha/part-2.json', preview)
            self.assertEqual(preview.count('  warning:'), 2)
            state = h.run(limit=5)
            self.assertEqual(state['stop_reason'], 'complete')
            prompts = [call['prompt'] for call in h.calls()]
            self.assertIn('Write out/alpha/part-1.json for part 1; leave {other} as is.', prompts[0])
            self.assertIn('- item: alpha\n- part: 1', prompts[0])
            self.assertIn('Write out/alpha/part-2.json for part 2;', prompts[1])

    def test_a_var_value_may_use_parameters_and_computed_parameters(self):
        # F-23: a var value's placeholders are filled in, so the prompt, writes and check get the real path.
        with tempfile.TemporaryDirectory() as tmp:
            workflow = shared_prompt_workflow()
            workflow['computed'] = {'kind': 'echo notes'}
            for n, step in enumerate(workflow['steps'], start=1):
                step['vars']['target'] = f'out/{{item}}/{{kind}}-{n}.json'
                step['writes'] = ['{target}']
                step['check'] = f'{PY} checks/verify.py {step["id"]} {{target}}'
            h = RepoHarness(tmp, workflow=workflow, files={'prompts/part.md': 'Write {target}.\n'}, actions=[
                {'write': {'out/alpha/notes-1.json': {'ok': True}}},
            ])
            preview = h.dry_run()
            self.assertIn('  vars: part=1, target=out/alpha/notes-1.json\n', preview)
            self.assertIn('  writes: out/alpha/notes-1.json\n', preview)
            self.assertNotIn('warning', preview)
            h.run(limit=5, pause_after=1)
            prompt = h.calls()[0]['prompt']
            self.assertIn('Write out/alpha/notes-1.json.', prompt)
            self.assertIn('- target: out/alpha/notes-1.json', prompt)
            self.assertEqual(h.state()['steps']['part-1']['findings'], [])

            workflow['steps'][1]['vars']['target'] = 'out/{part}.json'
            h.root.joinpath('workflow.json').write_text(json.dumps(workflow), encoding='utf-8')
            with self.assertRaisesRegex(jochi.Stop, "Unknown placeholder \\{part\\} in step 'part-2' variable 'target'"):
                h.dry_run()

    def test_a_write_group_may_use_the_steps_vars(self):
        with tempfile.TemporaryDirectory() as tmp:
            workflow = shared_prompt_workflow()
            workflow['write_groups'] = {'notes': ['out/{item}/notes-{part}.md']}
            for step in workflow['steps']:
                step['writes'].append('@notes')
            h = RepoHarness(tmp, workflow=workflow, files=SHARED_PROMPT)
            self.assertIn('  writes: out/alpha/part-1.json, out/alpha/notes-1.md', h.dry_run())

    def test_bad_vars_are_refused(self):
        cases = [
            ('same as a parameter', {'item': 'x'}, "Step 'part-1' variable 'item' has the same name as a workflow parameter"),
            ('not a string', {'part': 1}, "Step 'part-1' variable 'part' must be a string"),
            ('bad name', {'part': '1', 'a b': 'x'}, "Invalid variable name 'a b' in step 'part-1' 'vars'"),
            ('not an object', ['part'], "Step 'part-1' 'vars' must be an object"),
            ('missing in a step', {}, "Unknown placeholder \\{part\\} in step 'part-1' 'writes\\[0\\]'"),
        ]
        for label, step_vars, message in cases:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                workflow = shared_prompt_workflow()
                workflow['steps'][0]['vars'] = step_vars
                h = RepoHarness(tmp, workflow=workflow, files=SHARED_PROMPT)
                with self.assertRaisesRegex(jochi.Stop, message):
                    h.dry_run()


def computed_workflow(command):
    workflow = two_step_workflow()
    workflow['computed'] = {'slug': command}
    workflow['steps'][0]['writes'] = ['out/{slug}/*.json']
    workflow['steps'][0]['check'] = f'{PY} checks/verify.py step1 out/{{slug}}/one.json'
    return workflow


READ_NAME = f'{PY} -c "import pathlib; print(pathlib.Path(\'names/{{item}}.txt\').read_text().strip())"'


class ComputedParameterTests(unittest.TestCase):
    # F-02: a computed parameter is the one line its command prints when the run starts.
    def test_the_value_is_used_like_a_parameter_and_kept_on_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, workflow=computed_workflow(READ_NAME), files={'names/alpha.txt': 'lamp\n'}, actions=[
                {'write': {'out/lamp/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}}},
            ])
            preview = h.dry_run()
            self.assertIn('Parameters: item=alpha\nComputed: slug=lamp', preview)
            self.assertIn(f'  check: {PY} checks/verify.py step1 out/lamp/one.json', preview)
            paused = h.run(limit=5, pause_after=1)
            self.assertEqual(paused['computed'], {'slug': 'lamp'})
            self.assertIn('- item: alpha\n- slug: lamp', h.calls()[0]['prompt'])

            # The command would now print another value; the resumed run keeps the one it started with.
            h.root.joinpath('names/alpha.txt').write_text('torch\n', encoding='utf-8')
            h.git('commit', '-qam', 'rename')
            state = h.run(resume=True, limit=5, manual_subjects=('rename',))
            self.assertEqual((state['stop_reason'], state['computed']), ('complete', {'slug': 'lamp'}))
            self.assertIn('- slug: lamp', h.calls()[-1]['prompt'])

    def test_a_resume_refuses_a_changed_set_of_computed_parameters(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, workflow=computed_workflow(READ_NAME), files={'names/alpha.txt': 'lamp\n'}, actions=[
                {'write': {'out/lamp/one.json': {'ok': True}}},
            ])
            h.run(limit=5, pause_after=1)
            workflow = computed_workflow(READ_NAME)
            workflow['computed']['extra'] = 'echo x'
            h.root.joinpath('workflow.json').write_text(json.dumps(workflow), encoding='utf-8')
            with self.assertRaisesRegex(jochi.Stop, "computed parameters \\(slug, extra\\) differ from those saved "
                                                    "for unfinished run run-001 \\(slug\\)"):
                h.runner(resume=True)._prepare_config(h.state())
            corrupted = dict(h.state(), computed={'slug': 1})
            with self.assertRaisesRegex(jochi.Stop, "'computed' must map names to strings"):
                h.runner(resume=True)._prepare_config(corrupted)

    def test_the_commands_file_changes_are_undone(self):
        with tempfile.TemporaryDirectory() as tmp:
            command = f'{PY} -c "import pathlib; pathlib.Path(\'litter.txt\').write_text(\'x\'); print(\'lamp\')"'
            h = RepoHarness(tmp, workflow=computed_workflow(command))
            self.assertIn('Computed: slug=lamp', h.dry_run())
            self.assertFalse((h.root / 'litter.txt').exists())

    def test_bad_computed_parameters_are_refused(self):
        cases = [
            ('fails', f'{PY} -c "import sys; sys.exit(\'no name\')"',
             "Computed parameter 'slug' command exited 1: .*\nno name"),
            ('two lines', 'printf "a\\nb\\n"', "Computed parameter 'slug' must print exactly one non-empty line"),
            ('empty', 'true', "Computed parameter 'slug' must print exactly one non-empty line"),
            ('slow', f'{PY} -c "import time; time.sleep(30)"', "Computed parameter 'slug' timed out after 1s"),
            ('unknown placeholder', 'echo {later}', "Unknown placeholder \\{later\\} in computed parameter 'slug'"),
        ]
        for label, command, message in cases:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                h = RepoHarness(tmp, workflow=computed_workflow(command))
                with self.assertRaisesRegex(jochi.Stop, message):
                    h.dry_run(check_timeout=1)

    def test_bad_declarations_and_passing_one_with_param_are_refused(self):
        cases = [
            ('also a parameter', {'item': 'echo x'}, "Computed parameter 'item' is also listed in parameters"),
            ('bad name', {'a b': 'echo x'}, "Invalid computed parameter name in workflow: 'a b'"),
            ('not an object', ['echo x'], "Workflow 'computed' must be an object"),
            ('empty command', {'slug': ' '}, "Computed parameter 'slug' must be a non-empty string"),
        ]
        for label, computed, message in cases:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                workflow = computed_workflow('echo lamp')
                workflow['computed'] = computed
                h = RepoHarness(tmp, workflow=workflow)
                with self.assertRaisesRegex(jochi.Stop, message):
                    h.dry_run()
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, workflow=computed_workflow('echo lamp'))
            with self.assertRaisesRegex(jochi.Stop, 'computed by the workflow, not passed with --param: slug'):
                h.dry_run(params=['item=alpha', 'slug=x'])
            # A later computed parameter may use an earlier one.
            workflow = computed_workflow('echo lamp')
            workflow['computed']['shout'] = 'echo {slug}-{item}'
            workflow['steps'][1]['writes'] = ['out/{shout}/two.json']
            h.root.joinpath('workflow.json').write_text(json.dumps(workflow), encoding='utf-8')
            self.assertIn('Computed: slug=lamp, shout=lamp-alpha', h.dry_run())


if __name__ == '__main__':
    unittest.main()
