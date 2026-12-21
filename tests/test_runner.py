"""Standalone runner tests for Feature 01 (STORY-001 through STORY-009) using a stub agent."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from ralph import runner as ralph

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_RALPH = REPO_ROOT / 'tools/ralph'

STUB = '''#!{python}
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
root = Path(args[args.index('-C') + 1])
prompt = sys.stdin.read()
log = Path(os.environ['STUB_LOG'])
with log.open('a', encoding='utf-8') as stream:
    stream.write(json.dumps(dict(args=args, prompt=prompt)) + '\\n')
calls = sum(1 for _ in log.open(encoding='utf-8'))
actions = json.loads(Path(os.environ['STUB_ACTIONS']).read_text(encoding='utf-8'))
action = actions[calls - 1] if calls <= len(actions) else {{}}
for path, content in action.get('write', {{}}).items():
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content if isinstance(content, str) else json.dumps(content), encoding='utf-8')
for path in action.get('delete', []):
    (root / path).unlink(missing_ok=True)
if '-o' in args:
    Path(args[args.index('-o') + 1]).write_text(action.get('message', 'Completed pass.\\n'), encoding='utf-8')
sys.exit(action.get('exit', 0))
'''

CHECK_SCRIPT = '''import json, os, sys
from pathlib import Path

step_id = sys.argv[1]
target = Path(sys.argv[2])
queue_file = os.environ.get('CHECK_QUEUE')
if queue_file and Path(queue_file).is_file():
    queue = json.loads(Path(queue_file).read_text(encoding='utf-8'))
    if queue:
        entry = queue.pop(0)
        Path(queue_file).write_text(json.dumps(queue), encoding='utf-8')
        if 'stderr' in entry:
            sys.stderr.write(entry['stderr'])
        if 'raw_stdout' in entry:
            sys.stdout.write(entry['raw_stdout'])
        elif 'findings' in entry:
            sys.stdout.write(json.dumps(entry['findings']))
        sys.exit(entry.get('exit', 0))

if not target.is_file():
    print(json.dumps([{"owner": step_id, "check": "exists", "reason": f"Missing {target.as_posix()}"}]))
    sys.exit(1)
data = json.loads(target.read_text(encoding='utf-8'))
if not data.get('ok'):
    print(json.dumps([{"owner": step_id, "check": "content", "reason": data.get('error', 'ok is not true')}]))
    sys.exit(1)
sys.exit(0)
'''


class Harness:
    """Disposable target git repository with a 2-step workflow, real check subprocess, and stub agent."""

    def __init__(self, tmp, *, actions=(), check_queue=None, workflow=None):
        self.tmp = Path(tmp)
        self.root = self.tmp / 'target-repo'
        self.bin = self.tmp / 'bin'
        self.log = self.tmp / 'calls.jsonl'
        self.actions_file = self.tmp / 'actions.json'
        self.queue_file = self.tmp / 'check_queue.json'

        (self.root / 'prompts').mkdir(parents=True)
        (self.root / 'checks').mkdir(parents=True)
        (self.root / 'prompts/step1.md').write_text('Produce out/{item}/one.json with ok=true.\n', encoding='utf-8')
        (self.root / 'prompts/step2.md').write_text('Produce out/{item}/two.json with ok=true.\n', encoding='utf-8')
        (self.root / 'checks/verify.py').write_text(CHECK_SCRIPT, encoding='utf-8')

        default_wf = {
            'parameters': ['item'],
            'protected': ['checks/**', 'prompts/**', 'workflow.json'],
            'steps': [
                {
                    'id': 'step1',
                    'prompt': 'prompts/step1.md',
                    'writes': ['out/{item}/*.json'],
                    'check': f'{sys.executable} checks/verify.py step1 out/{{item}}/one.json',
                },
                {
                    'id': 'step2',
                    'prompt': 'prompts/step2.md',
                    'writes': ['out/{item}/two.json'],
                    'check': f'{sys.executable} checks/verify.py step2 out/{{item}}/two.json',
                },
            ],
        }
        (self.root / 'workflow.json').write_text(json.dumps(workflow or default_wf, indent=2), encoding='utf-8')

        self.bin.mkdir()
        codex = self.bin / 'codex'
        codex.write_text(STUB.format(python=sys.executable), encoding='utf-8')
        codex.chmod(0o755)

        self.git('init', '-q')
        self.git('config', 'user.name', 'test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'initial')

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
            options['params'] = ['item=alpha']
        options.setdefault('codex', str(self.bin / 'codex'))
        options.setdefault('out', lambda _: None)
        return ralph.Runner(self.root, **options)

    def run(self, **options):
        with patch.dict(os.environ, self.env()):
            return self.runner(**options).run()

    def state(self):
        return json.loads((self.root / '.ralph/state.json').read_text(encoding='utf-8'))

    def subjects(self):
        return self.git('log', '--format=%s').splitlines()


class ExternalCheckTests(unittest.TestCase):
    def test_exit_zero_advances_and_completes_two_step_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}, 'message': 'Step 1 done.\n'},
                {'write': {'out/alpha/two.json': {'ok': True}}, 'message': 'Step 2 done.\n'},
            ])
            state = h.run()
            self.assertEqual(state['stop_reason'], 'complete')
            self.assertTrue(state['finished'])
            self.assertEqual(state['passes'], 2)
            self.assertEqual(state['step_index'], 2)
            self.assertIsNone(state['step_id'])
            self.assertEqual(len(h.calls()), 2)

    def test_agent_claim_never_overrides_failing_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(
                tmp,
                actions=[{'message': 'All checks pass. Everything is complete!'}] * 2,
                check_queue=[
                    {'exit': 1, 'findings': [{'owner': 'step1', 'check': 'c1', 'reason': 'Missing field a'}]},
                    {'exit': 1, 'findings': [{'owner': 'step1', 'check': 'c2', 'reason': 'Missing field b'}]},
                ],
            )
            state = h.run(limit=2)
            self.assertEqual(state['step_index'], 0)
            self.assertEqual(state['step_id'], 'step1')
            self.assertEqual(state['stop_reason'], 'limit')
            self.assertIn('All checks pass', (h.root / '.ralph/runs/run-001/pass-01.md').read_text(encoding='utf-8'))
            self.assertTrue(all('Step step1' in c['prompt'].splitlines()[0] for c in h.calls()))

    def test_non_json_or_empty_failing_check_output_recorded_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(
                tmp,
                check_queue=[
                    {'exit': 2, 'raw_stdout': 'Traceback: boom\n', 'stderr': 'ValueError: bad'},
                ],
            )
            state = h.run(limit=1)
            self.assertEqual(state['step_index'], 0)
            self.assertEqual(len(state['findings']), 1)
            finding = state['findings'][0]
            self.assertEqual(finding['owner'], 'step1')
            self.assertEqual(finding['check'], 'check-output')
            self.assertIn('Traceback: boom', finding['reason'])
            self.assertIn('ValueError: bad', finding['reason'])

    def test_failure_id_uses_reason_when_check_field_omitted(self):
        f1 = [{'owner': 'step1', 'reason': 'Missing title'}]
        f2 = [{'owner': 'step1', 'reason': 'Missing summary'}]
        self.assertNotEqual(ralph.failure_id(f1), ralph.failure_id(f2))
        self.assertEqual(ralph.failure_id(f1 + f2), ralph.failure_id(f2 + f1))

        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(
                tmp,
                check_queue=[
                    {'exit': 1, 'findings': f1},
                    {'exit': 1, 'findings': f2},
                ],
            )
            state = h.run(limit=2)
            self.assertEqual(state['stop_reason'], 'limit')
            self.assertEqual(state['passes'], 2)


class PathEnforcementTests(unittest.TestCase):
    def test_editing_protected_file_reverts_all_and_halts(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp, actions=[{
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

    def test_editing_ralph_state_halts_with_checks_modified(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp, actions=[{
                'write': {'.ralph/state.json': '{"forged": true}'},
            }])
            state = h.run(limit=5)
            self.assertEqual(state['stop_reason'], 'checks modified')
            self.assertNotIn('forged', h.state())
            self.assertEqual(h.state()['step_index'], 0)

    def test_outside_writes_and_nested_single_star_reverted_while_valid_writes_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp, actions=[{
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
            self.assertEqual(state['step_index'], 0)
            self.assertEqual(state['findings'][0]['check'], 'paths')
            self.assertIn('out/alpha/nested/extra.json', state['findings'][0]['reason'])
            self.assertIn('notes.txt', state['findings'][0]['reason'])

    def test_repo_root_blocked_json_allowed_and_stops_run(self):
        blocker = {
            'owner': 'step1',
            'reason': 'Input specification is missing required table',
            'evidence': ['Checked repository root and prompts/step1.md'],
        }
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp, actions=[{'write': {'blocked.json': blocker}}])
            state = h.run(limit=5)
            self.assertEqual(state['stop_reason'], 'blocked')
            self.assertEqual(state['passes'], 1)
            self.assertTrue((h.root / 'blocked.json').is_file())

        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp, actions=[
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
            h = Harness(tmp, actions=[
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
            h = Harness(tmp, actions=[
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
            h = Harness(tmp)
            (h.root / 'dirty.txt').write_text('uncommitted', encoding='utf-8')
            with self.assertRaisesRegex(ralph.Stop, 'Uncommitted'):
                h.run()
            self.assertEqual(h.calls(), [])

        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp)
            h.git('rm', '-q', 'prompts/step2.md')
            h.git('commit', '-q', '-m', 'remove step2 prompt')
            with self.assertRaisesRegex(ralph.Stop, 'Missing prompt file'):
                h.run()
            self.assertNotIn('ralph/', h.git('branch', '--show-current'))

    def test_atomic_state_commits_and_progress_alignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp, actions=[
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
                        'run_id', 'workflow', 'params', 'branch', 'step_index', 'step_id',
                        'passes', 'findings', 'failure', 'stop_reason', 'finished',
                    },
                )
                self.assertEqual((snap['run_id'], snap['passes'], snap['step_index'], snap['finished']),
                                 ('run-001', 1, 0, False))
                r.one_pass()
                r.one_pass()

            final = h.state()
            self.assertEqual(final['stop_reason'], 'complete')
            self.assertEqual(h.git('branch', '--show-current').strip(), 'ralph/run-001')
            subjects = h.subjects()
            self.assertEqual(subjects[0], 'ralph run-001 step2 pass 3 pass')
            self.assertEqual(subjects[1], 'ralph run-001 step1 pass 2 pass')
            self.assertTrue(subjects[2].startswith('ralph run-001 step1 pass 1 '))

            lines = (h.root / '.ralph/progress.md').read_text(encoding='utf-8').splitlines()
            commits = h.git('log', '--reverse', '--format=%H %P').splitlines()[1:]
            self.assertEqual(len(lines), 3)
            for line, commit in zip(lines, commits):
                parent = commit.split()[1]
                self.assertIn('base ' + parent[:12], line)
            self.assertIn('check exit 1', lines[0])
            self.assertIn('check exit 0 · failure none', lines[1])

    def test_repeated_failure_stops_immediately(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(
                tmp,
                check_queue=[
                    {'exit': 1, 'findings': [{'owner': 'step1', 'check': 'schema', 'reason': 'bad v1'}]},
                    {'exit': 1, 'findings': [{'owner': 'step1', 'check': 'schema', 'reason': 'bad v2'}]},
                ],
            )
            state = h.run(limit=10)
            expected = ralph.failure_id([{'owner': 'step1', 'check': 'schema', 'reason': 'bad v1'}])
            self.assertEqual(state['stop_reason'], 'repeated ' + expected)
            self.assertEqual(state['passes'], 2)

    def test_resume_restores_params_and_rejects_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}}},
            ])
            with patch.dict(os.environ, h.env()):
                r = h.runner(limit=5)
                r.start()
                r.one_pass()
            first = h.state()
            self.assertEqual((first['stop_reason'], first['step_id'], first['finished']), (None, 'step2', False))

            with self.assertRaisesRegex(ralph.Stop, 'Unfinished run run-001 at step step2'):
                h.run()

            with self.assertRaisesRegex(ralph.Stop, 'Conflicting --param'):
                h.run(resume=True, params=['item=beta'])

            with self.assertRaisesRegex(ralph.Stop, 'Conflicting --workflow'):
                h.run(resume=True, workflow='other.json')

            dry_resumed = h.runner(resume=True).dry_run()
            self.assertIn('Run run-001 · branch ralph/run-001', dry_resumed)
            self.assertIn('Parameters: item=alpha', dry_resumed)

            calls_before = len(h.calls())
            with self.assertRaisesRegex(ralph.Stop, 'already reached pass limit'):
                h.run(resume=True, limit=1)
            self.assertEqual(len(h.calls()), calls_before)

            resumed = h.run(resume=True, limit=3)
            self.assertEqual(resumed['stop_reason'], 'complete')
            self.assertEqual(resumed['passes'], 2)
            self.assertEqual(resumed['params'], {'item': 'alpha'})


class DryRunAndCliTests(unittest.TestCase):
    def test_dry_run_previews_resolved_steps_and_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp)
            preview = h.runner().dry_run()
            self.assertIn('Run run-001 · branch ralph/run-001 · workflow workflow.json', preview)
            self.assertIn('Pass limit: 20', preview)
            self.assertIn('Protected: checks/**, prompts/**, workflow.json, .ralph/**, .ralph', preview)
            self.assertIn('Step 1: step1', preview)
            self.assertIn('writes: out/alpha/*.json', preview)
            self.assertIn('out/alpha/two.json', preview)
            self.assertEqual(h.calls(), [])
            self.assertEqual(h.git('status', '--porcelain'), '')
            branches = h.git('branch', '--format=%(refname:short)').split()
            self.assertEqual(len(branches), 1)

    def test_cli_wrapper_runs_in_external_target_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp, actions=[
                {'write': {'out/beta/one.json': {'ok': True}}, 'message': 'Done 1.\n'},
                {'write': {'out/beta/two.json': {'ok': True}}, 'message': 'Done 2.\n'},
            ])
            env = dict(os.environ, **h.env())

            dry = subprocess.run(
                ['bash', str(TOOLS_RALPH), '--param', 'item=beta', '--dry-run'],
                cwd=h.root,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertIn('out/beta/one.json', dry.stdout)

            bad = subprocess.run(
                ['bash', str(TOOLS_RALPH), '--dry-run'],
                cwd=h.root,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(bad.returncode, 1)
            self.assertIn('Missing required parameter', bad.stderr)

            real = subprocess.run(
                ['bash', str(TOOLS_RALPH), '--param', 'item=beta'],
                cwd=h.root,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(real.returncode, 0, real.stderr)
            self.assertEqual(h.state()['stop_reason'], 'complete')
            self.assertFalse((REPO_ROOT / '.ralph').exists())

    def test_example_workflow_dry_run_standalone_and_in_fresh_repo(self):
        example_dir = REPO_ROOT / 'examples/two-step'
        dry = subprocess.run(
            ['bash', str(TOOLS_RALPH), '--param', 'item=lantern', '--dry-run'],
            cwd=example_dir,
            capture_output=True,
            text=True,
        )
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn('Protected: checks/**, prompts/**, workflow.json, .ralph/**, .ralph', dry.stdout)
        self.assertIn('Step 1: spec', dry.stdout)
        self.assertIn('Step 2: summary', dry.stdout)
        self.assertIn('out/lantern/spec.json', dry.stdout)
        self.assertIn('out/lantern/summary.md', dry.stdout)

        with tempfile.TemporaryDirectory() as tmp:
            import shutil
            target_repo = Path(tmp) / 'fresh-repo'
            shutil.copytree(example_dir, target_repo)
            subprocess.run(['git', '-C', str(target_repo), 'init', '-q'], check=True)
            copied_dry = subprocess.run(
                ['bash', str(TOOLS_RALPH), '--param', 'item=lantern', '--dry-run'],
                cwd=target_repo,
                capture_output=True,
                text=True,
            )
            self.assertEqual(copied_dry.returncode, 0, copied_dry.stderr)
            self.assertIn('python3 checks/check_spec.py out/lantern/spec.json lantern', copied_dry.stdout)


if __name__ == '__main__':
    unittest.main()
