"""External Ralph loop. Start one fresh agent session per pass and decide continuation from external checks."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

from ralph.agents import (
    load_agents,
    render_agent_invocation,
    validate_agent_executable,
)
from ralph.workflow import (
    Stop,
    load_json,
    load_workflow,
    loads_json,
    matches_any,
    normalize_workflow_ref,
    parse_params,
    resolve_workflow,
    substitute_known,
)

RALPH_DIR = Path('.ralph')
STATE = RALPH_DIR / 'state.json'
PROGRESS = RALPH_DIR / 'progress.md'
RUNS = RALPH_DIR / 'runs'
RUNNER_PROTECTED = ('.ralph/**', '.ralph')
COMMON_WRITES = ('blocked.json',)
DEFAULT_LIMIT = 20
PROMPT_TEMPLATE = Path(__file__).resolve().parent / 'PROMPT.md'
_RUN_NUM = re.compile(r'^run-(\d+)$')


def failure_id(findings):
    """Stable across order. Hashes (owner, check) when check is present, else (owner, reason)."""
    pairs = sorted({
        (f['owner'], f['check'] if f.get('check') else f['reason'])
        for f in findings
    })
    return hashlib.sha256(json.dumps(pairs).encode()).hexdigest()[:12]


class Runner:
    def __init__(self, root, *, workflow=None, params=None, agent=None, agents=None,
                 limit=None, resume=False, timeout=3600, out=print):
        self.root = Path(root).resolve()
        self.workflow_arg = workflow
        self.params_arg = params
        self.agent_arg = agent
        self.agents_arg = agents
        if limit is not None and limit < 1:
            raise Stop('Pass limit must be at least 1')
        self.limit = DEFAULT_LIMIT if limit is None else limit
        self.resume = resume
        self.timeout = timeout
        self.out = out
        self.workflow_ref = None
        self.workflow = None
        self.agents_config = None
        self.agent_name = None
        self.agent_entry = None
        self.state = None

    # Paths and git

    def git(self, *args, check=True):
        result = subprocess.run(['git', '-C', str(self.root), *args], capture_output=True, text=True)
        if check and result.returncode:
            raise Stop('git failed: ' + ' '.join(args) + ' ' + result.stderr.strip())
        return result.stdout

    def changed(self):
        """Every changed, added or deleted path relative to the repository root."""
        paths = set()
        entries = self.git('status', '--porcelain=v1', '-z', '-uall').split('\0')
        expect_orig = False
        skip_orig = False
        for entry in entries:
            if expect_orig:
                if entry:
                    paths.add(entry)
                expect_orig = False
                continue
            if skip_orig:
                skip_orig = False
                continue
            if not entry:
                continue
            code, path = entry[:2], entry[3:]
            paths.add(path)
            if 'R' in code:
                expect_orig = True
            elif 'C' in code:
                skip_orig = True
        return sorted(paths)

    def revert(self, paths):
        head_out = self.git('ls-tree', '-r', '--name-only', 'HEAD', check=False)
        head_tracked = set(head_out.splitlines())
        staged_out = self.git('ls-files', check=False)
        staged = set(staged_out.splitlines())
        untracked = [p for p in paths if p not in head_tracked]
        tracked = [p for p in paths if p in head_tracked]
        for path in sorted(untracked, key=len, reverse=True):
            if path in staged:
                self.git('rm', '-q', '-f', '--cached', '--ignore-unmatch', '--', path, check=False)
            target = self.root / path
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
            else:
                target.unlink(missing_ok=True)
            parent = target.parent
            while parent != self.root and parent.exists():
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
        for path in tracked:
            self.git('checkout', 'HEAD', '--', path)

    def next_run_id(self):
        used = set()
        runs_dir = self.root / RUNS
        if runs_dir.is_dir():
            for entry in runs_dir.iterdir():
                match = _RUN_NUM.match(entry.name)
                if match:
                    used.add(int(match.group(1)))
        branches = self.git('branch', '--list', 'ralph/run-*', '--format=%(refname:short)', check=False)
        for line in branches.splitlines():
            name = line.strip().removeprefix('ralph/')
            match = _RUN_NUM.match(name)
            if match:
                used.add(int(match.group(1)))
        return f'run-{max(used, default=0) + 1:03d}'

    # State and workflow configuration

    def save(self):
        path = self.root / STATE
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            json.dump(self.state, stream, indent=2)
            stream.write('\n')
        os.replace(stream.name, path)

    def load_state(self):
        path = self.root / STATE
        if not path.is_file():
            return None
        try:
            return load_json(path)
        except (OSError, ValueError) as exc:
            raise Stop(f'Unreadable state file {STATE}: {exc}') from exc

    def _prepare_config(self, previous=None):
        """Resolve workflow and parameters for either a fresh run or a resumed run."""
        provided_params = parse_params(self.params_arg)
        if previous is not None:
            saved_wf = previous.get('workflow')
            saved_params = previous.get('params')
            if not isinstance(saved_wf, str) or not isinstance(saved_params, dict):
                raise Stop('Invalid state file: missing workflow or params')
            if self.workflow_arg is not None:
                given_wf = normalize_workflow_ref(self.root, self.workflow_arg)
                if given_wf != saved_wf:
                    raise Stop(
                        f"Conflicting --workflow {self.workflow_arg!r} for unfinished run "
                        f"{previous['run_id']} (expected {saved_wf!r})"
                    )
            if provided_params:
                conflicts = [
                    k for k, v in provided_params.items()
                    if k not in saved_params or str(saved_params[k]) != v
                ]
                if conflicts:
                    raise Stop(
                        f"Conflicting --param for unfinished run {previous['run_id']}: "
                        + ', '.join(conflicts)
                    )
            wf_ref = saved_wf
            params = {str(k): str(v) for k, v in saved_params.items()}
        else:
            spec = self.workflow_arg if self.workflow_arg is not None else 'workflow.json'
            wf_ref = normalize_workflow_ref(self.root, spec)
            params = provided_params

        raw_wf = load_workflow(self.root, wf_ref)
        resolved = resolve_workflow(self.root, raw_wf, params)
        return wf_ref, resolved

    def _prepare_agent(self, previous=None):
        """Load agents configuration, select the active agent, and verify its executable."""
        cfg = load_agents(self.root, self.agents_arg)
        if self.agent_arg is not None:
            if not isinstance(self.agent_arg, str) or not self.agent_arg.strip():
                raise Stop('Agent name must be a non-empty string')
            agent_name = self.agent_arg
        elif previous is not None:
            saved_agent = previous.get('agent')
            if isinstance(saved_agent, str) and saved_agent in cfg['agents']:
                agent_name = saved_agent
            else:
                agent_name = cfg['default_agent']
        else:
            agent_name = cfg['default_agent']

        if agent_name not in cfg['agents']:
            available = ', '.join(cfg['agents'])
            raise Stop(f'Unknown agent {agent_name!r} (available: {available})')

        entry = cfg['agents'][agent_name]
        validate_agent_executable(self.root, agent_name, entry)
        return cfg, agent_name, entry

    # DAG scheduling and state validation

    @staticmethod
    def _new_step_state():
        return {
            'status': 'pending',
            'findings': [],
            'retrigger_findings': [],
            'attempt_history': [],
            'last_failure': None,
            'retrigger_failures': {},
        }

    def ready_steps(self):
        """All non-passed step IDs in canonical topological order whose dependencies have passed."""
        steps_state = self.state['steps']
        steps_by_id = self.workflow['steps_by_id']
        return [
            sid
            for sid in self.workflow['order']
            if steps_state[sid]['status'] != 'passed'
            and all(steps_state[dep]['status'] == 'passed' for dep in steps_by_id[sid]['after'])
        ]

    def next_ready_step(self):
        """First ready step ID in canonical topological order, or None when complete."""
        ready = self.ready_steps()
        return ready[0] if ready else None

    @staticmethod
    def _validate_finding_list(items, expected_owner, label):
        if not isinstance(items, list):
            raise Stop(f'Invalid state file {STATE}: {label} must be a list')
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                raise Stop(f'Invalid state file {STATE}: {label}[{idx}] must be an object')
            owner = item.get('owner')
            reason = item.get('reason')
            if not isinstance(owner, str) or not owner.strip():
                raise Stop(f"Invalid state file {STATE}: {label}[{idx}] missing non-empty 'owner'")
            if owner != expected_owner:
                raise Stop(
                    f'Invalid state file {STATE}: {label}[{idx}] owner {owner!r} '
                    f'does not match step {expected_owner!r}'
                )
            if not isinstance(reason, str) or not reason.strip():
                raise Stop(f"Invalid state file {STATE}: {label}[{idx}] missing non-empty 'reason'")
            if 'check' in item and item['check'] is not None:
                if not isinstance(item['check'], str) or not item['check'].strip():
                    raise Stop(f"Invalid state file {STATE}: {label}[{idx}] 'check' must be a non-empty string")

    def _validate_steps_state(self, previous, resolved):
        if not isinstance(previous, dict):
            raise Stop(f'Invalid state file {STATE}: root must be a JSON object')
        passes = previous.get('passes')
        if isinstance(passes, bool) or not isinstance(passes, int) or passes < 0:
            raise Stop(f"Invalid state file {STATE}: 'passes' must be a non-negative integer")
        for key in ('run_id', 'branch'):
            val = previous.get(key)
            if not isinstance(val, str) or not val.strip():
                raise Stop(f'Invalid state file {STATE}: {key!r} must be a non-empty string')

        steps_state = previous.get('steps')
        if not isinstance(steps_state, dict):
            raise Stop(f"Invalid state file {STATE}: missing or malformed 'steps' mapping")

        order = resolved['order']
        expected_ids = set(order)
        actual_ids = set(steps_state.keys())
        if actual_ids != expected_ids:
            missing = [sid for sid in order if sid not in actual_ids]
            extra = sorted(actual_ids - expected_ids)
            parts = []
            if missing:
                parts.append('missing ' + ', '.join(missing))
            if extra:
                parts.append('unknown ' + ', '.join(extra))
            raise Stop(f"Invalid state file {STATE}: 'steps' mismatch with workflow ({'; '.join(parts)})")

        valid_statuses = ('pending', 'passed', 'needs_retry')
        for sid in order:
            entry = steps_state[sid]
            if not isinstance(entry, dict):
                raise Stop(f"Invalid state file {STATE}: step {sid!r} state must be an object")
            status = entry.get('status')
            if status not in valid_statuses:
                raise Stop(f'Invalid state file {STATE}: step {sid!r} has invalid status {status!r}')

            self._validate_finding_list(entry.get('findings'), sid, f"steps[{sid!r}].findings")
            self._validate_finding_list(
                entry.get('retrigger_findings'), sid, f"steps[{sid!r}].retrigger_findings"
            )

            history = entry.get('attempt_history')
            if not isinstance(history, list):
                raise Stop(f"Invalid state file {STATE}: steps[{sid!r}].attempt_history must be a list")
            for idx, rec in enumerate(history):
                if not isinstance(rec, dict):
                    raise Stop(
                        f"Invalid state file {STATE}: steps[{sid!r}].attempt_history[{idx}] must be an object"
                    )
                rec_pass = rec.get('pass')
                rec_agent = rec.get('agent')
                rec_rc = rec.get('exit_code')
                rec_outcome = rec.get('outcome')
                if isinstance(rec_pass, bool) or not isinstance(rec_pass, int) or rec_pass < 1:
                    raise Stop(
                        f"Invalid state file {STATE}: steps[{sid!r}].attempt_history[{idx}].pass must be an int >= 1"
                    )
                if not isinstance(rec_agent, str) or not rec_agent.strip():
                    raise Stop(
                        f"Invalid state file {STATE}: steps[{sid!r}].attempt_history[{idx}].agent must be non-empty"
                    )
                if isinstance(rec_rc, bool) or not isinstance(rec_rc, int):
                    raise Stop(
                        f"Invalid state file {STATE}: steps[{sid!r}].attempt_history[{idx}].exit_code must be an int"
                    )
                if not isinstance(rec_outcome, str) or not rec_outcome.strip():
                    raise Stop(
                        f"Invalid state file {STATE}: steps[{sid!r}].attempt_history[{idx}].outcome must be non-empty"
                    )

            if 'last_failure' not in entry:
                raise Stop(f"Invalid state file {STATE}: steps[{sid!r}] missing 'last_failure'")
            last_failure = entry['last_failure']
            if last_failure is not None and (not isinstance(last_failure, str) or not last_failure.strip()):
                raise Stop(
                    f"Invalid state file {STATE}: steps[{sid!r}].last_failure must be null or non-empty string"
                )

            retrigger_failures = entry.get('retrigger_failures')
            if not isinstance(retrigger_failures, dict):
                raise Stop(f"Invalid state file {STATE}: steps[{sid!r}].retrigger_failures must be an object")
            valid_sources = set(resolved['descendants'][sid])
            for source_id, fid in retrigger_failures.items():
                if source_id not in valid_sources:
                    raise Stop(
                        f"Invalid state file {STATE}: steps[{sid!r}].retrigger_failures key {source_id!r} "
                        f'is not a downstream dependent of {sid!r}'
                    )
                if not isinstance(fid, str) or not fid.strip():
                    raise Stop(
                        f"Invalid state file {STATE}: steps[{sid!r}].retrigger_failures[{source_id!r}] "
                        'must be a non-empty string'
                    )

        steps_by_id = resolved['steps_by_id']
        for sid in order:
            entry = steps_state[sid]
            if entry['status'] == 'passed':
                for dep in steps_by_id[sid]['after']:
                    if steps_state[dep]['status'] != 'passed':
                        raise Stop(
                            f'Inconsistent DAG state in {STATE}: passed step {sid!r} '
                            f'depends on non-passed step {dep!r} ({steps_state[dep]["status"]})'
                        )
                if entry['findings'] or entry['retrigger_findings']:
                    raise Stop(
                        f'Inconsistent DAG state in {STATE}: passed step {sid!r} cannot have active findings'
                    )

        ready = [
            sid
            for sid in order
            if steps_state[sid]['status'] != 'passed'
            and all(steps_state[dep]['status'] == 'passed' for dep in steps_by_id[sid]['after'])
        ]
        if not ready:
            raise Stop(f'Inconsistent DAG state in {STATE}: all steps are passed on an unfinished run')

        if 'step_id' in previous:
            step_id = previous['step_id']
            if not isinstance(step_id, str) or step_id not in ready:
                raise Stop(f'Invalid or non-ready step_id {step_id!r} in {STATE}')

    # Prompts

    def protected_globs(self):
        return tuple(self.workflow['protected']) + RUNNER_PROTECTED

    def writable_globs(self, step):
        return tuple(step['writes']) + COMMON_WRITES

    def prompt(self, step, findings):
        params = self.workflow['params']
        params_block = '\n'.join(f'- {k}: {v}' for k, v in params.items()) if params else 'None.'
        raw_instructions = (self.root / step['prompt']).read_text(encoding='utf-8').strip()
        instructions = substitute_known(raw_instructions, params)
        listed_lines = []
        for item in findings:
            if item.get('check'):
                listed_lines.append(f"- {item['owner']} · {item['check']} · {item['reason']}")
            else:
                listed_lines.append(f"- {item['owner']} · {item['reason']}")
        listed = '\n'.join(listed_lines) or 'None.'
        values = {
            'step_id': step['id'],
            'parameters': params_block,
            'prompt_path': step['prompt'],
            'instructions': instructions,
            'writes': ', '.join(step['writes']),
            'protected': ', '.join(self.protected_globs()),
            'findings': listed,
            'check': step['check'],
        }
        return PROMPT_TEMPLATE.read_text(encoding='utf-8').format_map(values)

    # Agent and external check execution

    def invoke(self, text, label):
        """One fresh, non-resumed agent session. Its final message is kept for the record only."""
        if self.agent_entry is None:
            self.agents_config, self.agent_name, self.agent_entry = self._prepare_agent(self.state)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            prompt_path = tmp_path / 'prompt.md'
            message_path = tmp_path / 'last.md'
            values = {
                'workdir': str(self.root),
                'prompt': text,
                'prompt_file': str(prompt_path),
                'message_file': str(message_path),
            }
            command, cwd, cmd_placeholders = render_agent_invocation(self.agent_entry, values)
            if 'prompt_file' in cmd_placeholders:
                prompt_path.write_text(text, encoding='utf-8')
            uses_prompt_arg = bool(cmd_placeholders & {'prompt', 'prompt_file'})
            uses_message_file = 'message_file' in cmd_placeholders
            run_kwargs = {'stdin': subprocess.DEVNULL} if uses_prompt_arg else {'input': text}
            try:
                result = subprocess.run(
                    command,
                    **run_kwargs,
                    text=True,
                    cwd=cwd,
                    timeout=self.timeout,
                    capture_output=True,
                )
            except FileNotFoundError as exc:
                if not Path(cwd).is_dir():
                    raise Stop(
                        f"Agent {self.agent_name!r} working directory 'cwd' not found: {cwd}"
                    ) from exc
                raise Stop(f'Agent executable not found for {self.agent_name!r}: {command[0]}') from exc
            except subprocess.TimeoutExpired as exc:
                self.out(f'{label} timed out after {self.timeout}s')
                if uses_message_file:
                    return message_path.read_text(encoding='utf-8') if message_path.is_file() else ''
                out = exc.stdout
                if isinstance(out, bytes):
                    out = out.decode('utf-8', errors='replace')
                return out if (out and out.strip()) else ''

            if uses_message_file:
                if message_path.is_file():
                    content = message_path.read_text(encoding='utf-8')
                    if content and content.strip():
                        return content
                details = '\n'.join(
                    part.strip() for part in (result.stdout, result.stderr) if part and part.strip()
                )
                if details:
                    return f'No final message (agent exited {result.returncode}).\n\n{details[-1000:]}\n'
                return ''

            if result.stdout and result.stdout.strip():
                return result.stdout
            if result.stderr and result.stderr.strip():
                details = result.stderr.strip()
                return f'No final message (agent exited {result.returncode}).\n\n{details[-1000:]}\n'
            return ''

    def run_check(self, step):
        """Execute step check command in repo root and return (exit_code, findings)."""
        step_id = step['id']
        try:
            result = subprocess.run(
                step['check'],
                shell=True,
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired:
            return 1, [{
                'owner': step_id,
                'check': 'timeout',
                'reason': f"Check command timed out after {self.timeout}s: {step['check']}",
            }]

        if result.returncode == 0:
            return 0, []

        return result.returncode, self._parse_check_findings(
            step_id, result.returncode, result.stdout, result.stderr
        )

    def _parse_check_findings(self, step_id, returncode, stdout, stderr):
        def bad_output(message):
            snippets = []
            if stdout and stdout.strip():
                snippets.append('stdout: ' + stdout.strip()[:400])
            if stderr and stderr.strip():
                snippets.append('stderr: ' + stderr.strip()[:400])
            context = f" ({'; '.join(snippets)})" if snippets else ' (empty output)'
            return [{
                'owner': step_id,
                'check': 'check-output',
                'reason': f'Check exited {returncode} with invalid findings output: {message}{context}',
            }]

        if not stdout or not stdout.strip():
            return bad_output('stdout was empty')
        try:
            raw = loads_json(stdout)
        except ValueError as exc:
            return bad_output(f'invalid JSON: {exc}')

        if not isinstance(raw, list) or not raw:
            return bad_output('expected a non-empty JSON list of findings')

        parsed = []
        for idx, item in enumerate(raw):
            if not isinstance(item, dict):
                return bad_output(f'finding[{idx}] is not an object')
            owner = item.get('owner')
            reason = item.get('reason')
            if not isinstance(owner, str) or not owner.strip():
                return bad_output(f"finding[{idx}] missing non-empty 'owner'")
            if not isinstance(reason, str) or not reason.strip():
                return bad_output(f"finding[{idx}] missing non-empty 'reason'")
            finding = {'owner': owner, 'reason': reason}
            if 'check' in item and item['check'] is not None:
                check_val = item['check']
                if not isinstance(check_val, str) or not check_val.strip():
                    return bad_output(f"finding[{idx}] 'check' must be a non-empty string")
                finding['check'] = check_val
            elif 'id' in item and item['id'] is not None:
                id_val = item['id']
                if not isinstance(id_val, str) or not id_val.strip():
                    return bad_output(f"finding[{idx}] 'id' must be a non-empty string")
                finding['check'] = id_val
            parsed.append(finding)
        return parsed

    # Pass handling

    def enforce_paths(self, step, findings):
        """Revert disallowed edits. Return a stop reason when protected files changed."""
        changed = self.changed()
        protected_patterns = self.protected_globs()
        protected_hits = [p for p in changed if matches_any(p, protected_patterns)]
        if protected_hits:
            self.revert(changed)
            self.out('Reverted pass that changed checks: ' + ', '.join(protected_hits))
            return 'checks modified'

        writable_patterns = self.writable_globs(step)
        outside = [p for p in changed if not matches_any(p, writable_patterns)]
        if outside:
            self.revert(outside)
            self.out(f"Reverted paths outside step {step['id']}: {', '.join(outside)}")
            findings.append({
                'owner': step['id'],
                'check': 'paths',
                'reason': 'Wrote outside writable paths: ' + ', '.join(outside),
            })
        return None

    def inspect_blocker(self, step, findings):
        path = self.root / 'blocked.json'
        if not path.is_file():
            return None

        def reject(problem):
            self.revert(['blocked.json'])
            self.out(f"Reverted invalid blocked.json in step {step['id']}: {problem}")
            findings.append({
                'owner': step['id'],
                'check': 'blocked',
                'reason': (
                    f'Invalid blocked.json ({problem}); expected a JSON object with '
                    'non-empty owner, reason, and evidence list'
                ),
            })
            return None

        try:
            data = load_json(path)
        except (OSError, ValueError) as exc:
            return reject(str(exc))
        if not isinstance(data, dict):
            return reject('root must be a JSON object')
        owner = data.get('owner')
        reason = data.get('reason')
        evidence = data.get('evidence')
        if not isinstance(owner, str) or not owner.strip():
            return reject("missing non-empty 'owner'")
        if not isinstance(reason, str) or not reason.strip():
            return reject("missing non-empty 'reason'")
        if (
            not isinstance(evidence, list)
            or not evidence
            or not all(isinstance(item, str) and item.strip() for item in evidence)
        ):
            return reject("missing non-empty 'evidence' list of strings")
        return data

    def commit(self, step_id, passes, outcome):
        self.git('add', '-A')
        subject = f"ralph {self.state['run_id']} {step_id} pass {passes} {outcome}"
        self.git('commit', '-q', '--allow-empty', '-m', subject)

    def log(self, step_id, passes, exit_code, failure, base):
        progress = self.root / PROGRESS
        progress.parent.mkdir(parents=True, exist_ok=True)
        agent = self.state.get('agent') or self.agent_name
        line = (
            f"- {datetime.now(timezone.utc).isoformat(timespec='seconds')} · {self.state['run_id']}"
            f" · agent {agent}"
            f" · step {step_id} · pass {passes} · check exit {exit_code} · failure {failure or 'none'}"
            f" · base {base[:12]}\n"
        )
        with progress.open('a', encoding='utf-8') as stream:
            stream.write(line)

    def keep_message(self, passes, message):
        path = self.root / RUNS / self.state['run_id'] / f'pass-{passes:02d}.md'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(message or 'No final message.\n', encoding='utf-8')

    def one_pass(self):
        state = self.state
        state['agent'] = self.agent_name
        step_id = self.next_ready_step()
        if step_id is None:
            state['step_id'] = None
            state['stop_reason'] = 'complete'
            state['finished'] = True
            return
        state['step_id'] = step_id
        step = self.workflow['steps_by_id'][step_id]
        step_state = state['steps'][step_id]

        state['passes'] += 1
        passes = state['passes']
        base = self.git('rev-parse', 'HEAD').strip()
        active_findings = list(step_state['retrigger_findings']) + list(step_state['findings'])
        message = self.invoke(self.prompt(step, active_findings), f'Pass {passes} ({step_id})')

        guard_findings = []
        check_rc = 0
        halted = self.enforce_paths(step, guard_findings)
        blocker = None if halted else self.inspect_blocker(step, guard_findings)
        log_failure = None
        outcome = 'pass'

        if halted:
            state['stop_reason'] = halted
            outcome = halted.replace(' ', '-')
            log_failure = outcome
        elif blocker:
            state['stop_reason'] = 'blocked'
            outcome = 'blocked'
            log_failure = 'blocked'
        else:
            check_rc, check_findings = self.run_check(step)
            if guard_findings:
                # Tainted pass: never retrigger upstream steps; record self-owned findings on active step only.
                self_findings = guard_findings + [f for f in check_findings if f['owner'] == step_id]
                step_state['status'] = 'needs_retry'
                step_state['findings'] = self_findings
                self_fid = failure_id(self_findings)
                if self_fid == step_state['last_failure']:
                    state['stop_reason'] = f'repeated {self_fid}'
                else:
                    step_state['last_failure'] = self_fid
                outcome = self_fid
                log_failure = self_fid
            elif not check_findings:
                for anc in self.workflow['ancestors'][step_id]:
                    state['steps'][anc]['retrigger_failures'].pop(step_id, None)
                step_state['status'] = 'passed'
                step_state['findings'] = []
                step_state['retrigger_findings'] = []
                step_state['last_failure'] = None
                outcome = 'pass'
                log_failure = None
            else:
                allowed_list = [step_id, *self.workflow['ancestors'][step_id]]
                allowed_set = set(allowed_list)
                bad_owners = list(dict.fromkeys(
                    f['owner'] for f in check_findings if f['owner'] not in allowed_set
                ))
                if bad_owners:
                    bad_display = ', '.join(bad_owners)
                    allowed_display = ', '.join(allowed_list)
                    contract_msg = (
                        f"Invalid finding owner(s) from step {step_id!r} check: {bad_display} "
                        f'(allowed owners: {allowed_display})'
                    )
                    self.out(contract_msg)
                    step_state['findings'] = [{
                        'owner': step_id,
                        'check': 'check-contract',
                        'reason': contract_msg,
                    }]
                    state['stop_reason'] = 'check contract'
                    outcome = 'check-contract'
                    log_failure = f'check-contract ({contract_msg})'
                else:
                    by_owner = {}
                    for item in check_findings:
                        by_owner.setdefault(item['owner'], []).append(item)
                    for anc in self.workflow['ancestors'][step_id]:
                        if anc not in by_owner:
                            state['steps'][anc]['retrigger_failures'].pop(step_id, None)

                    upstream_owners = [
                        anc for anc in self.workflow['ancestors'][step_id] if anc in by_owner
                    ]
                    self_findings = by_owner.get(step_id, [])
                    pass_failure = failure_id(check_findings)
                    outcome = pass_failure
                    log_failure = pass_failure

                    if not upstream_owners:
                        step_state['status'] = 'needs_retry'
                        step_state['findings'] = self_findings
                        self_fid = failure_id(self_findings)
                        state['step_id'] = self.next_ready_step()
                        if self_fid == step_state['last_failure']:
                            state['stop_reason'] = f'repeated {self_fid}'
                        else:
                            step_state['last_failure'] = self_fid
                    else:
                        invalidated = set()
                        for upstream in upstream_owners:
                            invalidated.update(self.workflow['descendants'][upstream])
                        upstream_set = set(upstream_owners)

                        for upstream in upstream_owners:
                            up_state = state['steps'][upstream]
                            up_state['status'] = 'needs_retry'
                            up_state['retrigger_findings'] = by_owner[upstream]
                            up_state['findings'] = []
                            up_state['last_failure'] = None

                        for dep_id in self.workflow['order']:
                            if dep_id not in invalidated or dep_id in upstream_set:
                                continue
                            dep_state = state['steps'][dep_id]
                            if dep_id == step_id and self_findings:
                                dep_state['status'] = 'needs_retry'
                                dep_state['findings'] = self_findings
                                dep_state['retrigger_failures'] = {}
                            else:
                                dep_state['status'] = 'pending'
                                dep_state['findings'] = []
                                dep_state['retrigger_findings'] = []
                                dep_state['last_failure'] = None
                                dep_state['retrigger_failures'] = {}

                        # Transition statuses and next ready step before evaluating repeated-failure stop.
                        state['step_id'] = self.next_ready_step()

                        repeated_fid = None
                        for upstream in upstream_owners:
                            up_fid = failure_id(by_owner[upstream])
                            up_state = state['steps'][upstream]
                            if up_fid == up_state['retrigger_failures'].get(step_id):
                                if repeated_fid is None:
                                    repeated_fid = up_fid
                            else:
                                up_state['retrigger_failures'][step_id] = up_fid

                        if self_findings:
                            self_fid = failure_id(self_findings)
                            if self_fid == step_state['last_failure']:
                                if repeated_fid is None:
                                    repeated_fid = self_fid
                            else:
                                step_state['last_failure'] = self_fid

                        if repeated_fid is not None:
                            state['stop_reason'] = f'repeated {repeated_fid}'

        exit_code = check_rc if check_rc else (0 if outcome == 'pass' else 1)
        step_state['attempt_history'].append({
            'pass': passes,
            'agent': self.agent_name,
            'exit_code': exit_code,
            'outcome': outcome,
        })
        next_id = self.next_ready_step()
        state['step_id'] = next_id
        if next_id is None and not state['stop_reason']:
            state['stop_reason'] = 'complete'

        self.keep_message(passes, message)
        self.log(step_id, passes, exit_code, log_failure, base)
        if passes >= self.limit and not state['stop_reason']:
            state['stop_reason'] = 'limit'
        if state['stop_reason']:
            state['finished'] = True
        self.save()
        self.commit(step_id, passes, outcome)

    # Run and dry-run

    @staticmethod
    def _format_command_template(entry):
        return ' '.join(
            shlex.quote(part) if (not part or any(ch.isspace() for ch in part)) else part
            for part in entry['command']
        )

    def _validate_resumable(self, previous):
        if not previous:
            raise Stop('No unfinished run to resume')
        if not isinstance(previous, dict):
            raise Stop(f'Invalid state file {STATE}: root must be a JSON object')
        if previous.get('stop_reason') == 'complete':
            raise Stop(f"Run {previous.get('run_id')} is already complete")
        wf_ref, resolved = self._prepare_config(previous)
        self._validate_steps_state(previous, resolved)
        if previous.get('stop_reason') == 'blocked' and (self.root / 'blocked.json').exists():
            raise Stop(
                f"Run {previous['run_id']} stopped on blocked.json; "
                'resolve the blocker and remove blocked.json before resuming'
            )
        agents_cfg, agent_name, agent_entry = self._prepare_agent(previous)
        return wf_ref, resolved, agents_cfg, agent_name, agent_entry

    def start(self):
        if self.changed():
            raise Stop('Uncommitted changes. Commit or stash them before starting a run.')
        previous = self.load_state()
        if self.resume:
            wf_ref, resolved, agents_cfg, agent_name, agent_entry = self._validate_resumable(previous)
            if previous.get('passes', 0) >= self.limit:
                raise Stop(
                    f"Run {previous['run_id']} already reached pass limit "
                    f"({previous['passes']} >= {self.limit})"
                )
            self.git('switch', '-q', previous['branch'])
            if previous.get('stop_reason') == 'blocked' and (self.root / 'blocked.json').exists():
                raise Stop(
                    f"Run {previous['run_id']} stopped on blocked.json; "
                    'resolve the blocker and remove blocked.json before resuming'
                )
            self.workflow_ref = wf_ref
            self.workflow = resolved
            self.agents_config = agents_cfg
            self.agent_name = agent_name
            self.agent_entry = agent_entry
            prev_stop = previous.get('stop_reason')
            if isinstance(prev_stop, str) and prev_stop.startswith('repeated '):
                for entry in previous['steps'].values():
                    entry['last_failure'] = None
                    entry['retrigger_failures'] = {}
            previous['steps'] = {sid: previous['steps'][sid] for sid in resolved['order']}
            previous['stop_reason'] = None
            previous['finished'] = False
            previous['agent'] = agent_name
            self.state = previous
            self.state['step_id'] = self.next_ready_step()
            return

        if previous and not previous.get('finished'):
            raise Stop(
                f"Unfinished run {previous['run_id']} at step {previous['step_id']}. Use --resume."
            )

        self.workflow_ref, self.workflow = self._prepare_config(None)
        self.agents_config, self.agent_name, self.agent_entry = self._prepare_agent(None)
        run_id = self.next_run_id()
        branch = f'ralph/{run_id}'
        self.git('switch', '-q', '-c', branch)
        steps_state = {sid: self._new_step_state() for sid in self.workflow['order']}
        self.state = {
            'run_id': run_id,
            'workflow': self.workflow_ref,
            'params': dict(self.workflow['params']),
            'agent': self.agent_name,
            'branch': branch,
            'step_id': None,
            'steps': steps_state,
            'passes': 0,
            'stop_reason': None,
            'finished': False,
        }
        self.state['step_id'] = self.next_ready_step()

    def run(self):
        self.start()
        if not self.state['finished'] and self.state['passes'] >= self.limit:
            raise Stop(
                f"Run {self.state['run_id']} already reached pass limit "
                f"({self.state['passes']} >= {self.limit})"
            )
        while not self.state['finished']:
            self.one_pass()
        step_label = self.state['step_id'] or 'complete'
        self.out(
            f"Stopped: {self.state['stop_reason']} · {self.state['run_id']} · step {step_label}"
            f" · {self.state['passes']} passes"
        )
        return self.state

    def dry_run(self):
        previous = self.load_state()
        if self.resume:
            wf_ref, resolved, agents_cfg, agent_name, agent_entry = self._validate_resumable(previous)
            run_id = previous['run_id']
            branch = previous['branch']
        else:
            wf_ref, resolved = self._prepare_config(None)
            agents_cfg, agent_name, agent_entry = self._prepare_agent(None)
            run_id = self.next_run_id()
            branch = f'ralph/{run_id}'

        self.workflow_ref = wf_ref
        self.workflow = resolved
        self.agents_config = agents_cfg
        self.agent_name = agent_name
        self.agent_entry = agent_entry
        cmd_template = self._format_command_template(agent_entry)
        lines = [
            f'Run {run_id} · branch {branch} · workflow {wf_ref}',
            f'Agent: {agent_name} · command: {cmd_template}',
            f'Pass limit: {self.limit}',
            'Protected: ' + ', '.join(self.protected_globs()),
        ]
        if resolved['params']:
            params_str = ', '.join(f'{k}={v}' for k, v in resolved['params'].items())
            lines.append(f'Parameters: {params_str}')
        for idx, sid in enumerate(resolved['order']):
            step = resolved['steps_by_id'][sid]
            if self.resume:
                status = previous['steps'][sid]['status']
                lines.append(f'Step {idx + 1}: {sid} [{status}]')
            else:
                lines.append(f'Step {idx + 1}: {sid}')
            after_str = ', '.join(step['after']) if step['after'] else 'none'
            lines.append(f'  after: {after_str}')
            lines.append(f"  prompt: {step['prompt']}")
            lines.append('  writes: ' + ', '.join(step['writes']))
            lines.append(f"  check: {step['check']}")
        return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workflow', help='Path to workflow.json (default: workflow.json)')
    parser.add_argument('--param', action='append', default=[], metavar='KEY=VALUE',
                        help='Named workflow parameter (repeatable)')
    parser.add_argument('--agent', metavar='NAME',
                        help='Agent name from agents.json (default: configured default_agent)')
    parser.add_argument('--agents', metavar='PATH',
                        help='Path to agents.json (default: <repo>/agents.json or bundled ralph/agents.json)')
    parser.add_argument('--resume', action='store_true', help='Resume an incomplete run')
    parser.add_argument('--dry-run', action='store_true', help='Validate and preview resolved workflow')
    parser.add_argument('--limit', type=int, help=f'Maximum passes (default: {DEFAULT_LIMIT})')
    parser.add_argument('--timeout', type=int, default=3600, help='Per-pass and check timeout in seconds')
    args = parser.parse_args(argv)
    try:
        runner = Runner(
            Path.cwd(),
            workflow=args.workflow,
            params=args.param,
            agent=args.agent,
            agents=args.agents,
            limit=args.limit,
            resume=args.resume,
            timeout=args.timeout,
        )
        if args.dry_run:
            print(runner.dry_run())
            return 0
        state = runner.run()
    except Stop as exc:
        print('Ralph stopped: ' + str(exc), file=sys.stderr)
        return 1
    return 0 if state['stop_reason'] == 'complete' else 1


if __name__ == '__main__':
    raise SystemExit(main())
