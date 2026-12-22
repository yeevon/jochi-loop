"""Standalone runner tests for Feature 01 and Feature 02 using declarative stub agents."""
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

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_RALPH = REPO_ROOT / 'tools/ralph'

STUB = '''#!{python}
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
name = 'unknown'
root = Path.cwd()
prompt_mode = 'stdin'
prompt = None
out_file = None
to_stdout = False

i = 0
while i < len(args):
    tok = args[i]
    if tok == '--name':
        name = args[i + 1]
        i += 2
    elif tok == '-C':
        root = Path(args[i + 1])
        i += 2
    elif tok == '--prompt-arg':
        prompt_mode = 'arg'
        prompt = args[i + 1]
        i += 2
    elif tok == '--prompt-file':
        prompt_mode = 'file'
        prompt = Path(args[i + 1]).read_text(encoding='utf-8')
        i += 2
    elif tok == '-o':
        out_file = Path(args[i + 1])
        i += 2
    elif tok == '--stdout':
        to_stdout = True
        i += 1
    else:
        i += 1

stdin_text = sys.stdin.read()
if prompt_mode == 'stdin':
    prompt = stdin_text

log = Path(os.environ['STUB_LOG'])
with log.open('a', encoding='utf-8') as stream:
    stream.write(json.dumps(dict(
        agent=name,
        args=args,
        cwd=str(Path.cwd()),
        prompt_mode=prompt_mode,
        stdin=stdin_text,
        prompt=prompt,
    )) + '\\n')

calls = sum(1 for _ in log.open(encoding='utf-8'))
actions = json.loads(Path(os.environ['STUB_ACTIONS']).read_text(encoding='utf-8'))
action = actions[calls - 1] if calls <= len(actions) else {{}}
for path, content in action.get('write', {{}}).items():
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content if isinstance(content, str) else json.dumps(content), encoding='utf-8')
for path in action.get('delete', []):
    (root / path).unlink(missing_ok=True)

message = action.get('message', 'Completed pass.\\n')
if 'stderr' in action:
    sys.stderr.write(action['stderr'])
if out_file is not None and message is not None:
    out_file.write_text(message, encoding='utf-8')
if to_stdout and message is not None:
    sys.stdout.write(message)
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
    """Disposable target git repository with a 2-step workflow, real check subprocess, and stub agents."""

    def __init__(self, tmp, *, actions=(), check_queue=None, workflow=None, agents=None):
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
            'protected': ['checks/**', 'prompts/**', 'workflow.json', 'agents.json'],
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

        default_agents = {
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
        (self.root / 'agents.json').write_text(json.dumps(agents or default_agents, indent=2), encoding='utf-8')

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
        self.run_bases = {}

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
        options.setdefault('out', lambda _: None)
        return ralph.Runner(self.root, **options)

    def assert_runner_commits(self, state=None, *, base=None, manual_subjects=()):
        st = state or self.state()
        ref_base = base or self.run_bases.get(st['run_id'], self.base_sha)
        subjects = [
            line for line in self.git('log', '--format=%s', f"{ref_base}..{st['branch']}").splitlines()
            if line
        ]
        remaining = list(subjects)
        for allowed in manual_subjects:
            if allowed not in remaining:
                raise AssertionError(
                    f"Expected manual commit {allowed!r} on {st['branch']}, got {subjects}"
                )
            remaining.remove(allowed)
        if len(remaining) != st['passes']:
            raise AssertionError(
                f"Expected {st['passes']} runner commit(s) on {st['branch']} from {ref_base[:12]}, "
                f'got {len(remaining)}: {subjects}'
            )
        prefix = f"ralph {st['run_id']} "
        for subj in remaining:
            if not subj.startswith(prefix):
                raise AssertionError(f"Non-runner commit detected on {st['branch']}: {subj!r}")
        return subjects

    def run(self, *, manual_subjects=(), **options):
        resume = bool(options.get('resume'))
        pre_start_head = None if resume else self.git('rev-parse', 'HEAD').strip()
        with patch.dict(os.environ, self.env()):
            state = self.runner(**options).run()
        if not resume:
            self.run_bases[state['run_id']] = pre_start_head
        self.assert_runner_commits(state, manual_subjects=manual_subjects)
        return state

    def dry_run(self, **options):
        with patch.dict(os.environ, self.env()):
            return self.runner(**options).dry_run()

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
            self.assertEqual(state['steps']['step1']['status'], 'passed')
            self.assertEqual(state['steps']['step2']['status'], 'passed')
            self.assertIsNone(state['step_id'])
            self.assertEqual(state['agent'], 'stdin_file')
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
            self.assertEqual(state['steps']['step1']['status'], 'needs_retry')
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
                    msg2 = f'Finished step 2 via {agent_name}.\n'
                    h = Harness(tmp, actions=[
                        {'write': {'out/alpha/one.json': {'ok': True}}, 'message': msg1},
                        {'write': {'out/alpha/two.json': {'ok': True}}, 'message': msg2},
                    ])
                    state = h.run(agent=agent_name)
                    self.assertEqual(state['stop_reason'], 'complete')
                    self.assertEqual(state['agent'], agent_name)

                    calls = h.calls()
                    self.assertEqual(len(calls), 2)
                    for idx, call in enumerate(calls, start=1):
                        self.assertEqual(call['agent'], agent_name)
                        self.assertEqual(Path(call['cwd']).resolve(), h.root.resolve())
                        self.assertEqual(call['prompt_mode'], expected_mode)
                        self.assertIn(f'Step step{idx}', call['prompt'])
                        self.assertIn(f'out/alpha/{"one" if idx == 1 else "two"}.json', call['prompt'])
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
                        (h.root / '.ralph/runs/run-001/pass-01.md').read_text(encoding='utf-8'),
                        msg1,
                    )
                    self.assertEqual(
                        (h.root / '.ralph/runs/run-001/pass-02.md').read_text(encoding='utf-8'),
                        msg2,
                    )

    def test_stdout_agent_falls_back_to_stderr_when_stdout_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp, actions=[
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
            saved_msg = (h.root / '.ralph/runs/run-001/pass-01.md').read_text(encoding='utf-8')
            self.assertIn('No final message (agent exited 0).', saved_msg)
            self.assertIn('diagnostic warning from agent', saved_msg)

    def test_unknown_agent_and_missing_executable_fail_before_branch_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp)
            initial_branch = h.git('branch', '--show-current').strip()

            with self.assertRaisesRegex(ralph.Stop, r"Unknown agent 'nonexistent'.*stdin_file"):
                h.run(agent='nonexistent')
            self.assertEqual(h.git('branch', '--show-current').strip(), initial_branch)
            self.assertEqual(h.git('branch', '--list', 'ralph/*').strip(), '')
            self.assertEqual(h.calls(), [])

            broken_agents = Path(tmp) / 'broken-agents.json'
            broken_agents.write_text(json.dumps({
                'agents': {
                    'ghost': {'command': ['missing-binary-for-ralph-test']},
                },
                'default_agent': 'ghost',
            }), encoding='utf-8')

            with self.assertRaisesRegex(ralph.Stop, 'executable not found'):
                h.run(agents=str(broken_agents))
            self.assertEqual(h.git('branch', '--show-current').strip(), initial_branch)
            self.assertEqual(h.git('branch', '--list', 'ralph/*').strip(), '')

    def test_missing_cwd_rejected_before_branch_creation_and_relative_command_runs_in_subdir_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp, actions=[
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

            with self.assertRaisesRegex(ralph.Stop, "working directory 'cwd' not found"):
                h.run(agents=str(custom_agents))
            self.assertEqual(h.git('branch', '--show-current').strip(), initial_branch)
            self.assertEqual(h.git('branch', '--list', 'ralph/*').strip(), '')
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
            self.assertEqual(h.state()['step_id'], 'step1')
            self.assertEqual(h.state()['steps']['step1']['status'], 'pending')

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
                        'run_id', 'workflow', 'params', 'agent', 'branch', 'step_id',
                        'steps', 'passes', 'stop_reason', 'finished',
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
                self.assertIn(' · agent stdin_file · ', line)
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
                r = h.runner(agent='arg_stdout', limit=5)
                r.start()
                r.one_pass()
            first = h.state()
            self.assertEqual(
                (first['stop_reason'], first['step_id'], first['finished'], first['agent']),
                (None, 'step2', False, 'arg_stdout'),
            )

            with self.assertRaisesRegex(ralph.Stop, 'Unfinished run run-001 at step step2'):
                h.run()

            with self.assertRaisesRegex(ralph.Stop, 'Conflicting --param'):
                h.run(resume=True, params=['item=beta'])

            with self.assertRaisesRegex(ralph.Stop, 'Conflicting --workflow'):
                h.run(resume=True, workflow='other.json')

            dry_resumed = h.dry_run(resume=True)
            self.assertIn('Run run-001 · branch ralph/run-001', dry_resumed)
            self.assertIn('Agent: arg_stdout', dry_resumed)
            self.assertIn('Parameters: item=alpha', dry_resumed)

            calls_before = len(h.calls())
            with self.assertRaisesRegex(ralph.Stop, 'already reached pass limit'):
                h.run(resume=True, limit=1)
            self.assertEqual(len(h.calls()), calls_before)

            # Resuming without --agent reuses the agent saved in state.json.
            resumed = h.run(resume=True, limit=3)
            self.assertEqual(resumed['stop_reason'], 'complete')
            self.assertEqual(resumed['passes'], 2)
            self.assertEqual(resumed['agent'], 'arg_stdout')
            self.assertEqual(resumed['params'], {'item': 'alpha'})
            self.assertEqual([c['agent'] for c in h.calls()], ['arg_stdout', 'arg_stdout'])

    def test_cross_agent_resume_after_limit_skips_completed_step_and_logs_both_agents(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}, 'message': 'Agent A step 1.\n'},
                {'write': {'out/alpha/two.json': {'ok': True}}, 'message': 'Agent B step 2.\n'},
            ])
            first = h.run(agent='stdin_file', limit=1)
            self.assertEqual(first['stop_reason'], 'limit')
            self.assertTrue(first['finished'])
            self.assertEqual(first['steps']['step1']['status'], 'passed')
            self.assertEqual(first['steps']['step2']['status'], 'pending')
            self.assertEqual(first['step_id'], 'step2')
            self.assertEqual(first['passes'], 1)
            self.assertEqual(first['agent'], 'stdin_file')

            # Switch away from ralph/run-001 before --resume to verify branch-switch commit auditing (BUG-009).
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

            progress_lines = (h.root / '.ralph/progress.md').read_text(encoding='utf-8').splitlines()
            self.assertEqual(len(progress_lines), 2)
            self.assertIn(' · agent stdin_file · step step1 · pass 1 · ', progress_lines[0])
            self.assertIn(' · agent arg_stdout · step step2 · pass 2 · ', progress_lines[1])

            with self.assertRaisesRegex(ralph.Stop, 'already complete'):
                h.run(resume=True, agent='stdin_stdout', limit=5)
            with self.assertRaisesRegex(ralph.Stop, 'already complete'):
                h.dry_run(resume=True, agent='stdin_stdout')

    def test_cross_agent_resume_after_repeated_failure_clears_failure_and_keeps_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(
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
            h = Harness(tmp, actions=[
                {'write': {'blocked.json': blocker}},
                {'write': {'out/alpha/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}}},
                {'write': {'out/alpha/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}}},
            ])
            blocked_state = h.run(agent='stdin_file', limit=5)
            self.assertEqual(blocked_state['stop_reason'], 'blocked')
            self.assertTrue(blocked_state['finished'])

            with self.assertRaisesRegex(ralph.Stop, 'remove blocked.json'):
                h.run(resume=True, agent='stdin_stdout', limit=5)
            self.assertEqual(len(h.calls()), 1)

            h.git('rm', '-q', 'blocked.json')
            h.git('commit', '-q', '-m', 'resolve blocker')

            resumed = h.run(resume=True, agent='stdin_stdout', limit=5, manual_subjects=('resolve blocker',))
            self.assertEqual(resumed['stop_reason'], 'complete')
            self.assertEqual(resumed['run_id'], 'run-001')
            self.assertEqual(resumed['passes'], 3)
            self.assertEqual(resumed['agent'], 'stdin_stdout')

            # Starting WITHOUT --resume after a finished run creates run-002.
            fresh = h.run(agent='arg_stdout', limit=5)
            self.assertEqual(fresh['run_id'], 'run-002')
            self.assertEqual(fresh['stop_reason'], 'complete')
            self.assertEqual(fresh['agent'], 'arg_stdout')


class DryRunAndCliTests(unittest.TestCase):
    def test_dry_run_previews_agent_command_template_and_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp)
            preview = h.dry_run(agent='arg_stdout')
            self.assertIn('Run run-001 · branch ralph/run-001 · workflow workflow.json', preview)
            self.assertIn(
                'Agent: arg_stdout · command: stub-agent --name arg_stdout --prompt-arg {prompt} --stdout',
                preview,
            )
            self.assertIn('Pass limit: 20', preview)
            self.assertIn('Protected: checks/**, prompts/**, workflow.json, agents.json, .ralph/**, .ralph', preview)
            self.assertIn('Step 1: step1', preview)
            self.assertIn('writes: out/alpha/*.json', preview)
            self.assertIn('out/alpha/two.json', preview)
            self.assertEqual(h.calls(), [])
            self.assertEqual(h.git('status', '--porcelain'), '')
            branches = h.git('branch', '--format=%(refname:short)').split()
            self.assertEqual(len(branches), 1)

            with self.assertRaisesRegex(ralph.Stop, "Unknown agent 'bogus'"):
                h.dry_run(agent='bogus')

    def test_cli_wrapper_runs_and_resumes_across_agents_in_external_target_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp, actions=[
                {'write': {'out/beta/one.json': {'ok': True}}, 'message': 'Done 1.\n'},
                {'write': {'out/beta/two.json': {'ok': True}}, 'message': 'Done 2.\n'},
            ])
            env = dict(os.environ, **h.env())

            dry = subprocess.run(
                ['bash', str(TOOLS_RALPH), '--param', 'item=beta', '--agent', 'file_stdout', '--dry-run'],
                cwd=h.root,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertIn('Agent: file_stdout · command: stub-agent --name file_stdout --prompt-file {prompt_file} --stdout', dry.stdout)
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

            part1 = subprocess.run(
                ['bash', str(TOOLS_RALPH), '--param', 'item=beta', '--agent', 'stdin_file', '--limit', '1'],
                cwd=h.root,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(part1.returncode, 1)
            self.assertEqual(h.state()['stop_reason'], 'limit')

            part2 = subprocess.run(
                ['bash', str(TOOLS_RALPH), '--resume', '--agent', 'stdin_stdout', '--limit', '3'],
                cwd=h.root,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(part2.returncode, 0, part2.stderr)
            self.assertEqual(h.state()['stop_reason'], 'complete')
            self.assertEqual(h.state()['agent'], 'stdin_stdout')
            self.assertFalse((REPO_ROOT / '.ralph').exists())

    def test_example_workflow_dry_run_standalone_and_in_fresh_repo(self):
        example_dir = REPO_ROOT / 'examples/two-step'
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / 'bin'
            bin_dir.mkdir()
            fake_codex = bin_dir / 'codex'
            fake_codex.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
            fake_codex.chmod(0o755)
            env = dict(os.environ, PATH=f"{bin_dir}:{os.environ.get('PATH', '')}")

            dry = subprocess.run(
                ['bash', str(TOOLS_RALPH), '--param', 'item=lantern', '--dry-run'],
                cwd=example_dir,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertIn('Agent: codex · command: codex exec -C {workdir}', dry.stdout)
            self.assertIn('Protected: checks/**, prompts/**, workflow.json, .ralph/**, .ralph', dry.stdout)
            self.assertIn('Step 1: spec', dry.stdout)
            self.assertIn('Step 2: summary', dry.stdout)
            self.assertIn('out/lantern/spec.json', dry.stdout)
            self.assertIn('out/lantern/summary.md', dry.stdout)

            target_repo = Path(tmp) / 'fresh-repo'
            shutil.copytree(example_dir, target_repo)
            subprocess.run(['git', '-C', str(target_repo), 'init', '-q'], check=True)
            copied_dry = subprocess.run(
                ['bash', str(TOOLS_RALPH), '--param', 'item=lantern', '--dry-run'],
                cwd=target_repo,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(copied_dry.returncode, 0, copied_dry.stderr)
            self.assertIn('python3 checks/check_spec.py out/lantern/spec.json lantern', copied_dry.stdout)


if __name__ == '__main__':
    unittest.main()
