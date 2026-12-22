"""External Ralph loop. Start one fresh agent session per pass and decide continuation from external checks."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

from ralph import checks, workspace
from ralph import state as state_store
from ralph.checks import failure_id
from ralph.state import PROGRESS, RUNS, STATE
from ralph.agents import (
    load_agents,
    render_agent_invocation,
    validate_agent_executable,
)
from ralph.workflow import (
    Stop,
    load_workflow,
    normalize_workflow_ref,
    parse_params,
    resolve_workflow,
    substitute_known,
)

RUNNER_PROTECTED = ('.ralph/**', '.ralph')
COMMON_WRITES = ('blocked.json',)
DEFAULT_LIMIT = 20
PROMPT_TEMPLATE = Path(__file__).resolve().parent / 'PROMPT.md'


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

    # State and workflow configuration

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

    def ready_steps(self):
        return state_store.ready_steps(self.state, self.workflow)

    def next_ready_step(self):
        return state_store.next_ready_step(self.state, self.workflow)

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

    # Pass handling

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
        base = workspace.git(self.root, 'rev-parse', 'HEAD').strip()
        active_findings = list(step_state['retrigger_findings']) + list(step_state['findings'])
        message = self.invoke(self.prompt(step, active_findings), f'Pass {passes} ({step_id})')

        guard_findings = []
        check_rc = 0
        halted, found, notices = workspace.enforce_paths(
            self.root, step_id, self.writable_globs(step), self.protected_globs()
        )
        guard_findings.extend(found)
        for notice in notices:
            self.out(notice)
        blocker = None
        if not halted:
            blocker, found, notices = workspace.inspect_blocker(self.root, step_id)
            guard_findings.extend(found)
            for notice in notices:
                self.out(notice)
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
            check_rc, check_findings = checks.run_check(self.root, step, timeout=self.timeout)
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
                bad_owners, allowed_list = checks.invalid_owners(
                    step_id, self.workflow['ancestors'][step_id], check_findings
                )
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
        state_store.save_state(self.root, self.state)
        workspace.commit_pass(
            self.root, f"ralph {self.state['run_id']} {step_id} pass {passes} {outcome}"
        )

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
        state_store.validate_steps_state(previous, resolved)
        if previous.get('stop_reason') == 'blocked' and (self.root / 'blocked.json').exists():
            raise Stop(
                f"Run {previous['run_id']} stopped on blocked.json; "
                'resolve the blocker and remove blocked.json before resuming'
            )
        agents_cfg, agent_name, agent_entry = self._prepare_agent(previous)
        return wf_ref, resolved, agents_cfg, agent_name, agent_entry

    def start(self):
        if workspace.changed_paths(self.root):
            raise Stop('Uncommitted changes. Commit or stash them before starting a run.')
        previous = state_store.load_state(self.root)
        if self.resume:
            wf_ref, resolved, agents_cfg, agent_name, agent_entry = self._validate_resumable(previous)
            if previous.get('passes', 0) >= self.limit:
                raise Stop(
                    f"Run {previous['run_id']} already reached pass limit "
                    f"({previous['passes']} >= {self.limit})"
                )
            workspace.git(self.root, 'switch', '-q', previous['branch'])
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
            self.state = state_store.prepare_resume_state(previous, resolved, agent_name)
            self.state['step_id'] = self.next_ready_step()
            return

        if previous and not previous.get('finished'):
            raise Stop(
                f"Unfinished run {previous['run_id']} at step {previous['step_id']}. Use --resume."
            )

        self.workflow_ref, self.workflow = self._prepare_config(None)
        self.agents_config, self.agent_name, self.agent_entry = self._prepare_agent(None)
        run_id = workspace.next_run_id(self.root, RUNS)
        branch = f'ralph/{run_id}'
        workspace.git(self.root, 'switch', '-q', '-c', branch)
        self.state = state_store.new_run_state(
            run_id, self.workflow_ref, self.workflow['params'], self.agent_name, branch,
            self.workflow['order'],
        )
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
        previous = state_store.load_state(self.root)
        if self.resume:
            wf_ref, resolved, agents_cfg, agent_name, agent_entry = self._validate_resumable(previous)
            run_id = previous['run_id']
            branch = previous['branch']
        else:
            wf_ref, resolved = self._prepare_config(None)
            agents_cfg, agent_name, agent_entry = self._prepare_agent(None)
            run_id = workspace.next_run_id(self.root, RUNS)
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
