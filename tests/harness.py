"""Shared stub-agent harness for runner tests: one disposable target repo with audited runner commits."""
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from jochi import runner as jochi
from jochi import state as state_store

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_JOCHI_LOOP = REPO_ROOT / 'tools/jochi-loop'

STUB = '''#!{python}
import json, os, subprocess, sys, time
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

def step_of(text):
    return text.splitlines()[0].split('Step ', 1)[-1].strip() if text else ''

actions = json.loads(Path(os.environ['STUB_ACTIONS']).read_text(encoding='utf-8'))
if isinstance(actions, dict):
    # Per-step action lists: concurrent sessions cannot rely on global call order.
    own_calls = sum(1 for line in log.open(encoding='utf-8') if step_of(json.loads(line)['prompt']) == step_of(prompt))
    sequence = actions.get(step_of(prompt), [])
    action = sequence[own_calls - 1] if own_calls <= len(sequence) else {{}}
else:
    calls = sum(1 for _ in log.open(encoding='utf-8'))
    action = actions[calls - 1] if calls <= len(actions) else {{}}
sync = action.get('sync')
if sync:
    # Start marker, then wait for a sibling's marker: proves the two sessions overlapped in time.
    sync_dir = Path(os.environ['STUB_SYNC'])
    sync_dir.mkdir(parents=True, exist_ok=True)
    (sync_dir / (sync['mark'] + '.started')).write_text('1', encoding='utf-8')
    deadline = time.time() + sync.get('timeout', 10)
    while not (sync_dir / (sync['wait_for'] + '.started')).exists():
        if time.time() > deadline:
            sys.stderr.write('sync timeout waiting for ' + sync['wait_for'] + '\\n')
            sys.exit(97)
        time.sleep(0.02)
if 'sleep_before' in action:
    time.sleep(action['sleep_before'])
for path, content in action.get('write', {{}}).items():
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content if isinstance(content, str) else json.dumps(content), encoding='utf-8')
for path in action.get('delete', []):
    (root / path).unlink(missing_ok=True)
for path in action.get('mkdir', []):
    (root / path).mkdir(parents=True, exist_ok=True)
for git_args in action.get('git', []):
    subprocess.run(['git', '-C', str(root), *git_args], check=True, capture_output=True)
for command in action.get('run', []):
    subprocess.run(command, shell=True, cwd=str(root), capture_output=True)

message = action.get('message', 'Completed pass.\\n')
if 'stderr' in action:
    sys.stderr.write(action['stderr'])
if out_file is not None and message is not None:
    out_file.write_text(message, encoding='utf-8')
if to_stdout and message is not None:
    sys.stdout.write(message)
sys.stdout.flush()
if 'sleep' in action:
    time.sleep(action['sleep'])
sys.exit(action.get('exit', 0))
'''

CHECK_SCRIPT = '''import json, os, sys, time
from pathlib import Path

step_id = sys.argv[1]
target = Path(sys.argv[2])
queue_file = os.environ.get('CHECK_QUEUE')
if queue_file and Path(queue_file).is_file():
    queue = json.loads(Path(queue_file).read_text(encoding='utf-8'))
    if queue:
        entry = queue.pop(0)
        Path(queue_file).write_text(json.dumps(queue), encoding='utf-8')
        if 'sleep' in entry:
            time.sleep(entry['sleep'])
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


PROTECTED = ['checks/**', 'prompts/**', 'workflow.json', 'agents.json']

# Prompt text per step id; prompts for ids not listed use the diamond style.
TWO_STEP_PROMPTS = {
    'step1': 'Produce out/{item}/one.json with ok=true.\n',
    'step2': 'Produce out/{item}/two.json with ok=true.\n',
}
DIAMOND_TARGETS = {
    'roster': 'roster.json',
    'step_a': 'part_a.json',
    'step_b': 'part_b.json',
    'reviewer': 'review.json',
}


def two_step_workflow():
    return {
        'parameters': ['item'],
        'protected': list(PROTECTED),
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


@contextlib.contextmanager
def pause_runs_after(total_passes):
    """Make a run stop as `limit` once it has made `total_passes` passes (and cap batches to fit)."""
    if total_passes is None:
        yield
        return
    real_at_limit = state_store.steps_at_limit
    real_batch = state_store.ready_batch

    def at_limit(state, workflow, limit):
        ready = state_store.ready_steps(state, workflow)
        if ready and state['passes'] >= total_passes:
            return ready[:1]
        return real_at_limit(state, workflow, limit)

    def batch(state, workflow, size):
        return real_batch(state, workflow, max(1, min(size, total_passes - state['passes'])))

    with patch.object(state_store, 'steps_at_limit', at_limit), patch.object(state_store, 'ready_batch', batch):
        yield


class RepoHarness:
    """Disposable target git repository with a real check subprocess and four stub agent modes.

    Queued check results (set_checks) override whatever files the scripted agent writes.
    Check queue entries: findings, raw_stdout, stderr, exit, sleep.
    Agent actions: write, delete, mkdir, git (list of argument lists), run (shell commands run at the
    root), message, stderr, exit, sleep,
    sleep_before, sync ({mark, wait_for, timeout}). Actions are a list (global call order) or a
    dict of per-step lists (needed when sessions run concurrently).
    """

    def __init__(self, tmp, *, actions=(), check_queue=None, workflow=None, default_params=None, files=None):
        self.tmp = Path(tmp)
        self.root = self.tmp / 'target-repo'
        self.bin = self.tmp / 'bin'
        self.log = self.tmp / 'calls.jsonl'
        self.actions_file = self.tmp / 'actions.json'
        self.queue_file = self.tmp / 'check_queue.json'

        wf_data = workflow or two_step_workflow()
        if default_params is None:
            default_params = ['topic=lantern'] if wf_data['parameters'] == ['topic'] else ['item=alpha']
        self.default_params = list(default_params)

        (self.root / 'prompts').mkdir(parents=True)
        (self.root / 'checks').mkdir(parents=True)
        for step in wf_data['steps']:
            sid = step['id']
            if 'prompt' not in step:
                continue  # a command step (F-07/F-08) has no prompt file
            text = TWO_STEP_PROMPTS.get(sid) or (
                f'Complete {sid}: write out/{{topic}}/{DIAMOND_TARGETS.get(sid, sid + ".json")} with ok=true.\n'
            )
            (self.root / step['prompt']).write_text(text, encoding='utf-8')
        (self.root / 'checks/verify.py').write_text(CHECK_SCRIPT, encoding='utf-8')
        for rel, content in (files or {}).items():
            target = self.root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding='utf-8')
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
        self.actions_file.write_text(json.dumps(actions if isinstance(actions, dict) else list(actions)), encoding='utf-8')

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
            # "# jochi-loop pass · Step <step_id>"
            out.append(first_line.split('Step ', 1)[1].strip())
        return out

    def env(self):
        env = {
            'STUB_LOG': str(self.log),
            'STUB_ACTIONS': str(self.actions_file),
            'STUB_SYNC': str(self.tmp / 'sync'),
            'PATH': f"{self.bin}:{os.environ.get('PATH', '')}",
        }
        if self.queue_file.is_file():
            env['CHECK_QUEUE'] = str(self.queue_file)
        return env

    def runner(self, **options):
        if not options.get('resume') and 'params' not in options:
            options['params'] = list(self.default_params)
        options.setdefault('out', lambda _: None)
        return jochi.Runner(self.root, **options)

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
        prefix = f"jochi {st['run_id']} "
        for subj in remaining:
            if not subj.startswith(prefix):
                raise AssertionError(f"Non-runner commit detected on {st['branch']}: {subj!r}")
        return subjects

    def run(self, *, manual_subjects=(), pause_after=None, **options):
        """Run and audit the commits. `pause_after=N` ends the run after N passes in total, saved the
        way a reached limit is (`limit`), for tests that need a run paused at a given pass."""
        resume = bool(options.get('resume'))
        pre_start_head = None if resume else self.git('rev-parse', 'HEAD').strip()
        with patch.dict(os.environ, self.env()), pause_runs_after(pause_after):
            state = self.runner(**options).run()
        if not resume:
            self.run_bases[state['run_id']] = pre_start_head
        self.assert_runner_commits(state, manual_subjects=manual_subjects)
        return state

    def cli(self, *args, manual_subjects=()):
        """Run tools/jochi-loop in the target repo; audit the run's commits whenever a run happened."""
        starts_run = '--dry-run' not in args and '--resume' not in args
        pre_start_head = self.git('rev-parse', 'HEAD').strip()
        prior_state = self.state() if (self.root / '.jochi/state.json').is_file() else None
        result = subprocess.run(
            ['bash', str(TOOLS_JOCHI_LOOP), *args],
            cwd=self.root,
            env=dict(os.environ, **self.env()),
            capture_output=True,
            text=True,
        )
        if '--dry-run' not in args and (self.root / '.jochi/state.json').is_file():
            state = self.state()
            if starts_run and state != prior_state:
                self.run_bases[state['run_id']] = pre_start_head
            self.assert_runner_commits(state, manual_subjects=manual_subjects)
        return result

    def dry_run(self, **options):
        with patch.dict(os.environ, self.env()):
            return self.runner(**options).dry_run()

    def state(self):
        return json.loads((self.root / '.jochi/state.json').read_text(encoding='utf-8'))

    def subjects(self):
        return self.git('log', '--format=%s').splitlines()
