"""External loop: one fresh agent session per pass, continuation decided by external checks.

`Runner` wires the other modules together (workflow, agents, workspace, checks, state) and owns
the CLI. It is the only module that prints, so the others can be tested without a run.

A run is stopped by Ctrl-C, by closing its terminal, or by `--stop` from another terminal. All
three cancel the running pass: its agent and check are killed with everything they started, the
tree goes back to the last recorded pass, and `--resume` reruns the step. Other ways of killing
the runner are not supported.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import contextlib
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import tempfile
import threading

from jochi import checks, processes, workspace
from jochi import state as state_store
from jochi.checks import failure_id  # re-exported: tests and callers import it from jochi.runner
from jochi.state import PROGRESS, RUNS, STATE
from jochi.agents import (
    load_agents,
    render_agent_invocation,
    validate_agent_executable,
)
from jochi.workflow import (
    Stop,
    concurrent_groups,
    load_workflow,
    loads_json,
    matches_any,
    normalize_workflow_ref,
    parse_params,
    refuse_overlapping_writes,
    resolve_workflow,
    substitute_known,
    unknown_placeholders,
)

RUNNER_PROTECTED = ('.jochi/**', '.jochi')
COMMON_WRITES = ('blocked.json', workspace.UPSTREAM)
HALTING_OUTCOMES = ('checks-modified', 'blocked', 'check-contract', 'main-tree-modified')
DEFAULT_LIMIT = 20
DEFAULT_CHECK_TIMEOUT = 600
RUN_BRANCH_PREFIX = 'jochi/'
EARLIER_REASON_LIMIT = 600  # characters: a wrapped test log repeated for every pass would swamp the prompt
COMMAND_AGENT = 'command'  # recorded as the agent of a command step's passes
PROMPT_TEMPLATE = Path(__file__).resolve().parent / 'PROMPT.md'
CLI = Path(__file__).resolve().parents[1] / 'tools' / 'jochi-loop'


class Runner:
    """One run: validate configuration, then execute passes until a stop reason is reached."""

    def __init__(self, root, *, workflow=None, params=None, agent=None, agents=None,
                 limit=None, resume=False, timeout=3600, check_timeout=DEFAULT_CHECK_TIMEOUT, max_workers=1,
                 out=print):
        self.root = Path(root).resolve()
        self.workflow_arg = workflow
        self.params_arg = params
        self.agent_arg = agent
        self.agents_arg = agents
        if limit is not None and limit < 1:
            raise Stop('Pass limit must be at least 1')
        self.limit = DEFAULT_LIMIT if limit is None else limit
        if max_workers < 1:
            raise Stop('Max workers must be at least 1')
        self.max_workers = max_workers
        self.resume = resume
        self.timeout = timeout
        self.check_timeout = check_timeout
        self.out = out
        self.check_problems = 0  # set by dry_run(run_checks=True)
        self.workflow_ref = None
        self.workflow = None
        self.agents_config = None
        self.agent_name = None
        self.agent_entry = None
        self.state = None
        self.stop_event = threading.Event()
        self.stop_file = None
        self.start_ref = None
        self.recorded_head = None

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
        compute = self.compute_parameter
        if previous is not None:
            # F-02: a resumed run keeps the values its start computed, even if a command would now print another.
            saved = previous.get('computed', {})
            if not isinstance(saved, dict) or not all(isinstance(v, str) for v in saved.values()):
                raise Stop(f"Invalid state file {STATE}: 'computed' must map names to strings")
            if list(saved) != list(raw_wf['computed']):
                raise Stop(
                    f"The workflow's computed parameters ({', '.join(raw_wf['computed']) or 'none'}) differ from "
                    f"those saved for unfinished run {previous['run_id']} ({', '.join(saved) or 'none'})"
                )
            compute = lambda name, command: saved[name]
        resolved = resolve_workflow(self.root, raw_wf, params, compute)
        return wf_ref, resolved

    def compute_parameter(self, name, command):
        """F-02: run a computed parameter's command once; its single line of output is the value."""
        try:
            with workspace.undoing_writes(self.root):
                result = processes.run_group(
                    command, shell=True, cwd=self.root, timeout=self.check_timeout, should_stop=lambda: False,
                )
        except subprocess.TimeoutExpired:
            raise Stop(f'Computed parameter {name!r} timed out after {self.check_timeout}s: {command}') from None
        if result.returncode:
            detail = result.stderr.strip()
            raise Stop(
                f'Computed parameter {name!r} command exited {result.returncode}: {command}'
                + (f'\n{detail}' if detail else '')
            )
        value = result.stdout.removesuffix('\n')
        if not value.strip() or '\n' in value:
            raise Stop(
                f'Computed parameter {name!r} must print exactly one non-empty line; '
                f'{command} printed {result.stdout!r}'
            )
        return value

    def _prepare_agent(self, resolved, previous=None):
        """Load agents configuration, select the active agent, and verify its executable.

        F-20: a workflow of only command steps starts no agent, so its executable is not required.
        """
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
        if uses_agent(resolved):
            validate_agent_executable(self.root, agent_name, entry)
        return cfg, agent_name, entry

    def _check_concurrency(self, resolved):
        if self.max_workers > 1:
            refuse_overlapping_writes(resolved, exempt=COMMON_WRITES)
            workspace.refuse_ignored_outputs(self.root, resolved['steps'])

    def _require_tracked_agent_executable(self, resolved, agent_name, entry):
        """Refuse an agent executable under `{workdir}` that a fresh working copy would not contain."""
        command_name = entry['command'][0]
        if (
            self.max_workers == 1
            or not uses_agent(resolved)
            or '/' not in command_name
            or (Path(command_name).is_absolute() and '{workdir}' not in command_name)
        ):
            return
        executable = Path(validate_agent_executable(self.root, agent_name, entry))
        if not executable.is_relative_to(self.root):
            return
        relative = executable.relative_to(self.root).as_posix()
        if not workspace.git(self.root, 'ls-tree', '--name-only', 'HEAD', '--', relative).strip():
            raise Stop(
                f'Agent {agent_name!r} executable {relative} is not tracked at HEAD, '
                'so it would be missing from isolated working copies'
            )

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
        params = {**self.workflow['params'], **self.workflow['computed'], **step['vars']}
        params_block = '\n'.join(f'- {k}: {v}' for k, v in params.items()) if params else 'None.'
        raw_instructions = (self.root / step['prompt']).read_text(encoding='utf-8').strip()
        instructions = substitute_known(raw_instructions, params)
        listed_lines = []
        for item in findings:
            owner = f"{item['owner']} ({item['label']})" if item.get('label') else item['owner']
            if item.get('check'):
                listed_lines.append(f"- {owner} · {item['check']} · {item['reason']}")
            else:
                listed_lines.append(f"- {owner} · {item['reason']}")
        listed = '\n'.join(listed_lines) or 'None.'
        values = {
            'step_id': step['id'],
            'parameters': params_block,
            'prompt_path': step['prompt'],
            'instructions': instructions,
            'writes': ', '.join(step['writes']),
            'ancestors': ', '.join(f'`{a}`' for a in self.workflow['ancestors'][step['id']])
            or 'none (this step has no earlier steps, so it cannot send work back)',
            'protected': ', '.join(self.protected_globs()),
            'findings': listed,
            'earlier': self.earlier_passes(step['id']),
            'check': f"{shlex.quote(str(CLI))} --run-check {shlex.quote(step['check'])}",
        }
        return PROMPT_TEMPLATE.read_text(encoding='utf-8').format_map(values)

    def earlier_passes(self, step_id):
        """F-26: a fresh session cannot know what earlier rounds decided, so it could undo them unaware."""
        found = state_store.earlier_findings(self.state, step_id) if self.state else []
        if not found:
            return 'None.'
        lines = []
        for number, reporter, item in found:
            route = f'`{reporter}` failed with' if item['owner'] == reporter else f"`{reporter}` sent `{item['owner']}`"
            check = f"{item['check']} · " if item.get('check') else ''
            reason = ' '.join(item['reason'].split())
            if len(reason) > EARLIER_REASON_LIMIT:
                reason = reason[:EARLIER_REASON_LIMIT].rstrip() + '… (cut)'
            lines.append(f'- Pass {number} · {route}: {check}{reason}')
        return (
            f'This run already made these decisions about `{step_id}`, oldest first. Some may be fixed by now:\n\n'
            + '\n'.join(lines)
            + '\n\nBefore you decide anything, read the final messages of the passes that raised and answered them, in '
            f"`{(RUNS / self.state['run_id']).as_posix()}/pass-NN.md` (`{PROGRESS.as_posix()}` lists which step each pass ran; "
            f'`{STATE.as_posix()}` has the findings in full). These decisions are settled, even where you would '
            'have chosen differently; they can be evaluated after the run. Reverse one, or ask for the opposite, only if '
            'it made something fail or contradicts the step instructions or their sources, and say which in your finding '
            'or final message. Preference is not a reason. Judge everything else in the current files afresh. If the '
            'step instructions say to disregard earlier passes, follow the step instructions.'
        )

    # Agent and external check execution

    def invoke(self, step_id, text, workdir=None):
        """One fresh, non-resumed agent session for `step_id`; return (final message, timed out).

        Never prints, so it is safe to call from a worker thread. The final message is kept
        for the record only.
        """
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            prompt_path = tmp_path / 'prompt.md'
            message_path = tmp_path / 'last.md'
            values = {
                'workdir': str(workdir or self.root),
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
            groups = tmp_path / 'groups'
            groups.mkdir()
            env = dict(
                checks.step_env(step_id, self.workflow['ancestors'][step_id]),
                JOCHI_CHECK_TIMEOUT=str(self.check_timeout),
                JOCHI_GROUPS=str(groups),
            )
            try:
                result = processes.run_group(
                    command,
                    **run_kwargs,
                    cwd=cwd,
                    timeout=self.timeout,
                    should_stop=self.stop_requested,
                    env=env,
                )
            except FileNotFoundError as exc:
                if not Path(cwd).is_dir():
                    raise Stop(
                        f"Agent {self.agent_name!r} working directory 'cwd' not found: {cwd}"
                    ) from exc
                raise Stop(f'Agent executable not found for {self.agent_name!r}: {command[0]}') from exc
            except subprocess.TimeoutExpired as exc:
                if uses_message_file:
                    return (message_path.read_text(encoding='utf-8') if message_path.is_file() else ''), True
                out = exc.stdout
                return (out if (out and out.strip()) else ''), True
            finally:
                # Checks the agent ran through --run-check have groups of their own; end them with the session.
                processes.kill_recorded_groups(groups)

            if uses_message_file:
                if message_path.is_file():
                    content = message_path.read_text(encoding='utf-8')
                    if content and content.strip():
                        return content, False
                details = '\n'.join(
                    part.strip() for part in (result.stdout, result.stderr) if part and part.strip()
                )
                if details:
                    return f'No final message (agent exited {result.returncode}).\n\n{details[-1000:]}\n', False
                return '', False

            if result.stdout and result.stdout.strip():
                return result.stdout, False
            if result.stderr and result.stderr.strip():
                details = result.stderr.strip()
                return f'No final message (agent exited {result.returncode}).\n\n{details[-1000:]}\n', False
            return '', False

    # Pass handling

    def log(self, step_id, passes, exit_code, failure, base):
        progress = self.root / PROGRESS
        progress.parent.mkdir(parents=True, exist_ok=True)
        agent = self.pass_agent(step_id)
        line = (
            f"- {datetime.now(timezone.utc).isoformat(timespec='seconds')} · {self.state['run_id']}"
            f" · agent {agent}"
            f" · step {step_id} · pass {passes} · attempt {state_store.step_passes(self.state, step_id)}"
            f" · check exit {exit_code} · failure {failure or 'none'}"
            f" · base {base[:12]}\n"
        )
        with progress.open('a', encoding='utf-8') as stream:
            stream.write(line)

    def keep_message(self, passes, message):
        path = self.root / RUNS / self.state['run_id'] / f'pass-{passes:02d}.md'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(message or 'No final message.\n', encoding='utf-8')

    def pass_agent(self, step_id):
        if self.workflow['steps_by_id'][step_id]['run'] is not None:
            return COMMAND_AGENT
        return self.state.get('agent') or self.agent_name

    def run_command(self, step_id, workdir=None):
        """Run a command step's `run` the way a check runs; return (message, findings)."""
        step = self.workflow['steps_by_id'][step_id]
        exit_code, findings = checks.run_check(
            workdir or self.root, {**step, 'check': step['run']}, timeout=self.check_timeout,
            step_ids=self.workflow['steps_by_id'], ancestors=self.workflow['ancestors'][step_id],
            should_stop=self.stop_requested,
        )
        return f"Ran command: {step['run']}\nExit code: {exit_code}\n", findings

    def pass_prompt(self, step_id):
        step_state = self.state['steps'][step_id]
        findings = list(step_state['retrigger_findings']) + list(step_state['findings'])
        return self.prompt(self.workflow['steps_by_id'][step_id], findings)

    def one_pass(self):
        """Run one pass, or one concurrent batch of passes when `max_workers` is above 1."""
        state = self.state
        state['agent'] = self.agent_name
        # The limit is per step (see record_pass), so a batch is bounded only by the worker count.
        size = self.max_workers
        batch = state_store.ready_batch(state, self.workflow, size)
        if not batch:
            state['step_id'] = None
            state['stop_reason'] = 'complete'
            state['finished'] = True
            return
        base = workspace.git(self.root, 'rev-parse', 'HEAD').strip()
        self.recorded_head = base
        members = [(step_id, state['passes'] + offset) for offset, step_id in enumerate(batch, start=1)]
        if self.max_workers == 1:
            self.single_tree_pass(*members[0], base)
        else:
            self.concurrent_batch(members, base)

    def single_tree_pass(self, step_id, passes, base):
        step = self.workflow['steps_by_id'][step_id]
        self.state['step_id'] = step_id
        self.state['passes'] = passes
        command_findings = None
        if step['run'] is not None:
            message, command_findings = self.run_command(step_id)
        else:
            message, timed_out = self.invoke(step_id, self.pass_prompt(step_id))
            if timed_out:
                self.out(f'Pass {passes} ({step_id}) timed out after {self.timeout}s')
        halted, guard_findings, notices = workspace.enforce_paths(
            self.root, step_id, self.writable_globs(step), self.protected_globs()
        )
        self.finish_pass(step_id, passes, base, message, halted, guard_findings, notices, command_findings)

    def concurrent_batch(self, members, base):
        """Run the members in isolated copies at once, then apply their results in canonical order."""
        state = self.state
        prompts = {
            step_id: self.pass_prompt(step_id) for step_id, _ in members
            if self.workflow['steps_by_id'][step_id]['run'] is None
        }
        created = []
        try:
            results = self.dispatch(members, base, prompts, created)
            discard = self.refuse_main_tree_edits(base)
            for step_id, passes in members:
                message, timed_out, copy, command_findings = results[step_id]
                if discard:
                    self.record_unapplied(step_id, passes, base, message, 'discarded')
                elif step_id not in state_store.ready_steps(state, self.workflow):
                    self.record_unapplied(step_id, passes, base, message, 'superseded')
                else:
                    step = self.workflow['steps_by_id'][step_id]
                    state['step_id'] = step_id
                    if timed_out:
                        self.out(f'Pass {passes} ({step_id}) timed out after {self.timeout}s')
                    halted, guard_findings, notices = workspace.enforce_copy_paths(
                        copy, self.root, base, step_id, self.writable_globs(step), self.protected_globs()
                    )
                    outcome = self.finish_pass(
                        step_id, passes, base, message, halted, guard_findings, notices, command_findings
                    )
                    discard = outcome in HALTING_OUTCOMES
        finally:
            for copy in created:
                workspace.remove_copy(self.root, copy)

    def refuse_main_tree_edits(self, base):
        """Revert and report edits an agent made straight to the main repository during a batch.

        The main tree is clean, on the run branch, and at `base` when a batch starts, and nothing
        is copied back before results are applied. Any change, new commit, or branch switch is
        therefore unattributable to one step. Returns whether the batch must be discarded.
        """
        state = self.state
        stray = workspace.changed_paths(self.root)
        head = workspace.git(self.root, 'rev-parse', 'HEAD').strip()
        branch = workspace.git(self.root, 'symbolic-ref', '--short', '-q', 'HEAD', check=False).strip()
        moved = head != base or branch != state['branch']
        if not stray and not moved:
            return False
        notices = []
        if moved:
            subjects = workspace.git(self.root, 'log', '--format=%s', f'{base}..{head}', check=False).splitlines()
            notices.append(
                f"Reset the run branch to {base[:12]}: HEAD moved during the batch (on {branch or 'a detached HEAD'}"
                + (f"; commits: {'; '.join(subjects)}" if subjects else '') + ')'
            )
            workspace.git(self.root, 'switch', '-q', '-f', state['branch'])
            workspace.git(self.root, 'reset', '-q', '--hard', base)
        leftover = workspace.changed_paths(self.root)
        workspace.revert_paths(self.root, leftover)
        if stray:
            protected = [p for p in stray if matches_any(p, self.protected_globs())]
            notices.append(
                'Reverted edits made to the main tree during the batch: ' + ', '.join(stray)
                + (f" (protected: {', '.join(protected)})" if protected else '')
            )
        for notice in notices:
            self.out(notice)
        state['stop_reason'] = 'main tree modified'
        return True

    def dispatch(self, members, base, prompts, created):
        """Run every member's session or command on a thread pool.

        Returns {step_id: (message, timed_out, copy, command_findings)}; command_findings is None for agent steps.

        Workers only create a copy, invoke the agent, and return: they never touch run state,
        `.jochi/`, the main tree, or `self.out`.
        """
        run_id = self.state['run_id']

        def work(step_id):
            copy = workspace.create_copy(self.root, base, run_id, step_id)
            created.append(copy)
            if step_id not in prompts:
                message, command_findings = self.run_command(step_id, workdir=copy)
                return message, False, copy, command_findings
            message, timed_out = self.invoke(step_id, prompts[step_id], workdir=copy)
            return message, timed_out, copy, None

        with ThreadPoolExecutor(max_workers=len(members)) as pool:
            futures = [(step_id, pool.submit(work, step_id)) for step_id, _ in members]
            return {step_id: future.result() for step_id, future in futures}

    def finish_pass(self, step_id, passes, base, message, halted, guard_findings, notices, command_findings=None):
        """Inspect the blocker, run the check, transition, and record; return the outcome.

        `command_findings` is a command step's result: findings from a failed command are the pass's
        result and its `check` is skipped; after a clean command the optional `check` runs.
        """
        state = self.state
        first_stop = state['stop_reason']
        blocker = upstream = None
        if not halted:
            blocker, found, more = workspace.inspect_blocker(self.root, step_id)
            guard_findings = guard_findings + found
            notices = notices + more
        # Consumed even when unused, so an upstream report is never committed.
        report, found, more = workspace.inspect_upstream(self.root, step_id, self.workflow['ancestors'][step_id])
        if not halted and not blocker:
            upstream = report
            guard_findings = guard_findings + found
            notices = notices + more
            if upstream and guard_findings:
                notices.append(f'Ignored the upstream report from step {step_id}: its pass broke the path rules')
        for notice in notices:
            self.out(notice)

        check_rc = 0
        check_findings = []
        if halted:
            state['stop_reason'] = halted
            outcome = log_failure = halted.replace(' ', '-')
        elif blocker:
            state['stop_reason'] = 'blocked'
            outcome = log_failure = 'blocked'
        elif upstream:
            # The agent says its step cannot be judged until the ancestor is fixed, so its check is skipped.
            check_findings = [upstream]
            outcome, log_failure, _ = state_store.apply_check_result(
                state, self.workflow, step_id, guard_findings, check_findings
            )
        elif command_findings or self.workflow['steps_by_id'][step_id]['check'] is None:
            check_findings = command_findings or []
            outcome, log_failure, notice = state_store.apply_check_result(
                state, self.workflow, step_id, guard_findings, check_findings
            )
            if notice:
                self.out(notice)
        else:
            step = self.workflow['steps_by_id'][step_id]
            check_rc, check_findings = checks.run_check(
                self.root, step, timeout=self.check_timeout,
                step_ids=self.workflow['steps_by_id'], ancestors=self.workflow['ancestors'][step_id],
                should_stop=self.stop_requested,
            )
            outcome, log_failure, notice = state_store.apply_check_result(
                state, self.workflow, step_id, guard_findings, check_findings
            )
            if notice:
                self.out(notice)
        # Within a batch the first stop reason wins, except that a halt must replace an earlier
        # `repeated` stop: a halt can leave `blocked.json` or protected-path fallout that a
        # `repeated` stop would let `--resume` ignore.
        if first_stop and not (outcome in HALTING_OUTCOMES and first_stop.startswith('repeated ')):
            state['stop_reason'] = first_stop

        exit_code = check_rc if check_rc else (0 if outcome == 'pass' else 1)
        # A pass that broke the path rules or the owner rule keeps only the findings the step was given.
        kept = guard_findings or outcome == 'check-contract'
        findings = state['steps'][step_id]['findings'] if kept else check_findings
        self.record_pass(step_id, passes, base, message, outcome, exit_code, log_failure, findings)
        return outcome

    def record_unapplied(self, step_id, passes, base, message, outcome):
        """Record a batch member whose result was not applied (`superseded` or `discarded`)."""
        self.record_pass(step_id, passes, base, message, outcome, 1, outcome)

    def record_pass(self, step_id, passes, base, message, outcome, exit_code, log_failure, findings=()):
        """Append the attempt, write the pass message and progress line, save state, and commit."""
        state = self.state
        state['passes'] = passes
        state['steps'][step_id]['attempt_history'].append({
            'pass': passes,
            'agent': self.pass_agent(step_id),
            'exit_code': exit_code,
            'outcome': outcome,
            **({'findings': list(findings)} if findings else {}),
        })
        next_id = self.next_ready_step()
        state['step_id'] = next_id
        if next_id is None and not state['stop_reason']:
            state['stop_reason'] = 'complete'

        self.keep_message(passes, message)
        self.log(step_id, passes, exit_code, log_failure, base)
        # Each step gets at most `limit` passes: stop once a step that must run again has used them.
        if not state['stop_reason'] and state_store.steps_at_limit(state, self.workflow, self.limit):
            state['stop_reason'] = 'limit'
        if state['stop_reason']:
            state['finished'] = True
        state_store.save_state(self.root, state)
        workspace.commit_pass(self.root, f"jochi {state['run_id']} {step_id} pass {passes} {outcome}")
        self.recorded_head = workspace.git(self.root, 'rev-parse', 'HEAD').strip()

    # Stopping

    def stop_requested(self):
        """True once Ctrl-C, a terminal hangup, or `--stop` asked this run to stop. Safe from worker threads."""
        if not self.stop_event.is_set() and self.stop_file is not None and self.stop_file.exists():
            self.stop_event.set()
        return self.stop_event.is_set()

    @contextlib.contextmanager
    def stop_signals(self):
        """Turn Ctrl-C and a terminal hangup into a stop request for the duration of the run."""
        if threading.current_thread() is not threading.main_thread():
            yield  # signal handlers can only be set from the main thread; `--stop` still works
            return
        previous = {sig: signal.signal(sig, lambda signum, frame: self.stop_event.set())
                    for sig in (signal.SIGINT, signal.SIGHUP)}
        try:
            yield
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)

    def cancel_pass(self):
        """Put the tree back to the last recorded pass and end the run as `stopped`.

        The saved state is left at the last recorded pass, so `--resume` reruns the cancelled step
        and the branch keeps exactly one commit per counted pass. A new run stopped before its first
        pass leaves no branch behind.
        """
        state = self.state
        target = self.recorded_head or workspace.git(self.root, 'rev-parse', 'HEAD').strip()
        head = workspace.git(self.root, 'rev-parse', 'HEAD').strip()
        branch = workspace.git(self.root, 'symbolic-ref', '--short', '-q', 'HEAD', check=False).strip()
        if head != target or branch != state['branch']:
            workspace.git(self.root, 'switch', '-q', '-f', state['branch'])
            workspace.git(self.root, 'reset', '-q', '--hard', target)
        workspace.revert_paths(self.root, workspace.changed_paths(self.root))
        self.stop_file.unlink(missing_ok=True)
        saved = state_store.load_state(self.root)
        if saved is None or saved.get('run_id') != state['run_id']:
            workspace.git(self.root, 'switch', '-q', *self.start_ref)
            workspace.git(self.root, 'branch', '-q', '-D', state['branch'])
            state['passes'] = 0
            state['step_id'] = None
        else:
            self.state = state = saved
        state['stop_reason'] = 'stopped'
        state['finished'] = True

    # Run and dry-run

    @staticmethod
    def _format_command_template(entry):
        return ' '.join(
            shlex.quote(part) if (not part or any(ch.isspace() for ch in part)) else part
            for part in entry['command']
        )

    def _validate_resumable(self, previous):
        if not previous:
            raise Stop(self._no_run_to_resume())
        if not isinstance(previous, dict):
            raise Stop(f'Invalid state file {STATE}: root must be a JSON object')
        if previous.get('stop_reason') == 'complete':
            raise Stop(f"Run {previous.get('run_id')} is already complete")
        wf_ref, resolved = self._prepare_config(previous)
        state_store.validate_steps_state(previous, resolved)
        state_store.refuse_blocked_resume(self.root, previous)
        agents_cfg, agent_name, agent_entry = self._prepare_agent(resolved, previous)
        return wf_ref, resolved, agents_cfg, agent_name, agent_entry

    def _no_run_to_resume(self):
        """F-18: run state is committed only on its run branch, so name the run branches to resume from."""
        refs = workspace.git(
            self.root, 'for-each-ref', '--format=%(refname:short)', f'refs/heads/{RUN_BRANCH_PREFIX}',
        ).split()
        resumable = []
        for ref in refs:
            text = workspace.git(self.root, 'show', f'{ref}:{STATE.as_posix()}', check=False)
            if not text:
                continue
            try:
                saved = loads_json(text)
            except ValueError:
                # A broken state is still a run the user may want to look at; --resume there reports the error.
                saved = None
            if not isinstance(saved, dict) or saved.get('stop_reason') != 'complete':
                resumable.append(ref)
        if not resumable:
            return 'No unfinished run to resume'
        return (
            f"No unfinished run to resume on this branch. Run state is kept on the run branch: "
            f"{', '.join(resumable)}. Switch to {'it' if len(resumable) == 1 else 'one'} "
            f"(git switch {resumable[-1]}) and resume there."
        )

    def start(self):
        """Prepare a fresh run on a new branch, or load and validate a resumed one."""
        if workspace.changed_paths(self.root):
            raise Stop('Uncommitted changes. Commit or stash them before starting a run.')
        # A request left over from a run that had already ended must not stop this one.
        self.stop_file = workspace.stop_request_path(self.root)
        self.stop_file.unlink(missing_ok=True)
        start_branch = workspace.git(self.root, 'symbolic-ref', '--short', '-q', 'HEAD', check=False).strip()
        self.start_ref = [start_branch] if start_branch else ['--detach', workspace.git(self.root, 'rev-parse', 'HEAD').strip()]
        # At any --max-workers: a killed concurrent run may be resumed single-tree.
        workspace.prune_copies(self.root)
        previous = state_store.load_state(self.root)
        if self.resume:
            wf_ref, resolved, agents_cfg, agent_name, agent_entry = self._validate_resumable(previous)
            at_limit = state_store.steps_at_limit(previous, resolved, self.limit)
            if at_limit:
                raise Stop(
                    f"Run {previous['run_id']} already reached pass limit: step {at_limit[0]} has "
                    f"{state_store.step_passes(previous, at_limit[0])} passes (limit {self.limit})"
                )
            self._check_concurrency(resolved)
            self._require_tracked_agent_executable(resolved, agent_name, agent_entry)
            workspace.git(self.root, 'switch', '-q', previous['branch'])
            # Re-check after the switch: the run branch may hold a blocker this branch lacks.
            state_store.refuse_blocked_resume(self.root, previous)
            self.workflow_ref = wf_ref
            self.workflow = resolved
            self.agents_config = agents_cfg
            self.agent_name = agent_name
            self.agent_entry = agent_entry
            self.state = state_store.prepare_resume_state(previous, resolved, agent_name)
            if 'start_ref' not in self.state and not start_branch.startswith(RUN_BRANCH_PREFIX):
                # A run saved before the start branch was recorded: the branch resumed from is the best guess.
                self.state['start_ref'] = self.start_ref
            self.state['step_id'] = self.next_ready_step()
            return

        if previous and not previous.get('finished'):
            raise Stop(
                f"Unfinished run {previous['run_id']} at step {previous['step_id']}. Use --resume."
            )
        if start_branch.startswith(RUN_BRANCH_PREFIX):
            # F-18: a run started here would inherit the earlier run's generated files and commits.
            back = (previous or {}).get('start_ref')
            hint = f' (git switch {shlex.join(back)})' if back else ''
            raise Stop(
                f'On run branch {start_branch}. Switch back to the branch you started from{hint} '
                'before starting a new run.'
            )

        self.workflow_ref, self.workflow = self._prepare_config(None)
        self.agents_config, self.agent_name, self.agent_entry = self._prepare_agent(self.workflow)
        self._check_concurrency(self.workflow)
        self._require_tracked_agent_executable(self.workflow, self.agent_name, self.agent_entry)
        run_id = workspace.next_run_id(self.root, RUNS)
        branch = f'{RUN_BRANCH_PREFIX}{run_id}'
        workspace.git(self.root, 'switch', '-q', '-c', branch)
        self.state = state_store.new_run_state(
            run_id, self.workflow_ref, self.workflow['params'], self.agent_name, branch,
            self.workflow['order'],
        )
        self.state['start_ref'] = self.start_ref
        self.state['computed'] = dict(self.workflow['computed'])
        self.state['step_id'] = self.next_ready_step()

    def run(self):
        """Start (or resume) and run passes until stopped; return the final state."""
        self.start()
        with self.stop_signals():
            while not self.state['finished']:
                try:
                    if self.stop_requested():
                        raise processes.Cancelled()
                    self.one_pass()
                except processes.Cancelled:
                    self.cancel_pass()
        # F-21: no step is current when the run completed, or when it stopped before recording a pass.
        step_label = self.state['step_id'] or ('complete' if self.state['stop_reason'] == 'complete' else 'none')
        at_limit = (
            state_store.steps_at_limit(self.state, self.workflow, self.limit)
            if self.state['stop_reason'] == 'limit' else []
        )
        repeated_fid = self.state['stop_reason'].removeprefix('repeated ')
        recurring = (
            state_store.recurring_failure(self.state, repeated_fid)
            if repeated_fid != self.state['stop_reason'] else None
        )
        try:
            for sid in at_limit:
                self.out(f'Step {sid} reached the limit of {self.limit} passes')
            if recurring:
                sid, count = recurring
                self.out(f'Step {sid} failed with {repeated_fid} {count} times since it last passed')
            if repeated_fid != self.state['stop_reason']:
                explained = self.explain_repeat(repeated_fid)
                if explained:
                    self.out(explained)
            self.out(
                f"Stopped: {self.state['stop_reason']} · {self.state['run_id']} · step {step_label}"
                f" · loop {state_store.loop_count(self.state)} · {self.state['passes']} passes"
            )
            current = workspace.git(self.root, 'symbolic-ref', '--short', '-q', 'HEAD', check=False).strip()
            back = self.state.get('start_ref')
            if current == self.state['branch'] and back:
                self.out(f'On branch {current}. To return: git switch {shlex.join(back)}')
        except OSError:
            pass  # the terminal was closed; the outcome is recorded in .jochi/ and on the run branch
        return self.state

    def explain_repeat(self, fid):
        """F-25: say who reported the repeated findings, what they are, and whether the fix changed anything."""
        found = state_store.repeated_findings(self.state, fid)
        if found is None:
            return None
        owner, reporter, findings = found
        names = ', '.join(dict.fromkeys(
            item.get('check') or item['reason'].splitlines()[0][:60] for item in findings
        ))
        if reporter == owner:
            text = f'Step {owner} failed with the same findings again: {names}'
        else:
            text = f'Step {reporter} sent the same findings to {owner} again: {names}'
        history = self.state['steps'][owner]['attempt_history']
        if history:
            subject = f"jochi {self.state['run_id']} {owner} pass {history[-1]['pass']} "
            commit = workspace.git(
                self.root, 'log', '-1', '--format=%H', '--fixed-strings', f'--grep={subject}', check=False,
            ).strip()
            changed = commit and [
                path for path in workspace.git(
                    self.root, 'diff-tree', '-r', '--no-commit-id', '--name-only', '--root', commit,
                ).splitlines()
                if not path.startswith(f'{state_store.JOCHI_DIR.as_posix()}/')
            ]
            if commit and not changed:
                text += f" ({owner}'s last pass changed no files)"
        return text

    def dry_run(self, run_checks=False):
        """Validate everything `run()` would and return the resolved plan as text; changes nothing.

        With `run_checks`, also run every step's check once on the current tree, undoing its file
        changes, and report crashes and invalid owners (F-05); `self.check_problems` counts them.
        """
        previous = state_store.load_state(self.root)
        if self.resume:
            wf_ref, resolved, agents_cfg, agent_name, agent_entry = self._validate_resumable(previous)
            run_id = previous['run_id']
            branch = previous['branch']
        else:
            wf_ref, resolved = self._prepare_config(None)
            agents_cfg, agent_name, agent_entry = self._prepare_agent(resolved)
            run_id = workspace.next_run_id(self.root, RUNS)
            branch = f'{RUN_BRANCH_PREFIX}{run_id}'

        self.workflow_ref = wf_ref
        self.workflow = resolved
        self.agents_config = agents_cfg
        self.agent_name = agent_name
        self.agent_entry = agent_entry
        self._check_concurrency(resolved)
        self._require_tracked_agent_executable(resolved, agent_name, agent_entry)
        cmd_template = self._format_command_template(agent_entry)
        lines = [
            f'Run {run_id} · branch {branch} · workflow {wf_ref}',
            f'Agent: {agent_name} · command: {cmd_template}',
            f'Pass limit: {self.limit} per step',
            f'Max workers: {self.max_workers}',
            'Protected: ' + ', '.join(self.protected_globs()),
        ]
        if resolved['params']:
            params_str = ', '.join(f'{k}={v}' for k, v in resolved['params'].items())
            lines.append(f'Parameters: {params_str}')
        if resolved['computed']:
            lines.append('Computed: ' + ', '.join(f'{k}={v}' for k, v in resolved['computed'].items()))
        if self.max_workers > 1:
            for group in concurrent_groups(resolved):
                lines.append('Concurrent: ' + ', '.join(group))
        for idx, sid in enumerate(resolved['order']):
            step = resolved['steps_by_id'][sid]
            if self.resume:
                status = previous['steps'][sid]['status']
                lines.append(f'Step {idx + 1}: {sid} [{status}]')
            else:
                lines.append(f'Step {idx + 1}: {sid}')
            after_str = ', '.join(step['after']) if step['after'] else 'none'
            lines.append(f'  after: {after_str}')
            if step['vars']:
                lines.append('  vars: ' + ', '.join(f'{k}={v}' for k, v in step['vars'].items()))
            if step['run'] is not None:
                lines.append(f"  run: {step['run']}")
            else:
                lines.append(f"  prompt: {step['prompt']}")
                text = (self.root / step['prompt']).read_text(encoding='utf-8')
                values = {**resolved['params'], **resolved['computed'], **step['vars']}
                unknown = unknown_placeholders(text, values)
                if unknown:
                    # F-24: prompt files may hold literal braces, so this warns instead of refusing.
                    lines.append(
                        '  warning: the prompt file leaves ' + ', '.join(f'{{{name}}}' for name in unknown)
                        + ' as written (not a parameter, computed parameter, or var of this step)'
                    )
            lines.append('  writes: ' + ', '.join(step['writes']))
            lines.append(f"  check: {step['check'] or 'none'}")
        self.check_problems = 0
        if run_checks:
            lines.append('Checks (each run once on the current tree; their file changes are undone):')
            lines.extend(f'  {sid}: {self.try_check(sid)}' for sid in resolved['order'])
            lines.append(f'Check problems: {self.check_problems}')
        return '\n'.join(lines)

    def try_check(self, step_id):
        """Run one step's check for the dry run and describe the result; count contract problems."""
        step = self.workflow['steps_by_id'][step_id]
        if step['check'] is None:
            return 'no check (command step; its run command is not executed)'
        ancestors = self.workflow['ancestors'][step_id]
        with workspace.undoing_writes(self.root):
            exit_code, findings = checks.run_check(
                self.root, step, timeout=self.check_timeout, step_ids=self.workflow['steps_by_id'],
                ancestors=ancestors,
            )
        if not exit_code:
            return 'exit 0'
        problems = [f for f in findings if f.get('check') in ('check-output', 'timeout')]
        if problems:
            self.check_problems += 1
            return f"problem · {problems[0]['check']}: {problems[0]['reason']}"
        bad, allowed = checks.invalid_owners(step_id, ancestors, findings)
        if bad:
            self.check_problems += 1
            return (
                f"problem · invalid owner(s) {', '.join(map(repr, bad))} (allowed step ids: {', '.join(allowed)}); "
                'a real run would halt with check contract'
            )
        owners = list(dict.fromkeys(
            f"{f['owner']} ({f['label']})" if f.get('label') else f['owner'] for f in findings
        ))
        return f"exit {exit_code} · {len(findings)} finding(s) · owners: {', '.join(owners)}"


def uses_agent(resolved):
    """Whether any step is an agent step, as opposed to a command step."""
    return any(step['prompt'] is not None for step in resolved['steps'])


def check_timeout_from_env():
    """The check timeout the runner gave this agent session, or the default when run by hand."""
    raw = os.environ.get('JOCHI_CHECK_TIMEOUT')
    if raw is None:
        return DEFAULT_CHECK_TIMEOUT
    if not raw.isdigit() or int(raw) < 1:
        raise Stop(f'JOCHI_CHECK_TIMEOUT must be a whole number of seconds, got {raw!r}')
    return int(raw)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='jochi-loop', description=__doc__)
    parser.add_argument('--workflow', help='Path to workflow.json (default: workflow.json)')
    parser.add_argument('--param', action='append', default=[], metavar='KEY=VALUE',
                        help='Named workflow parameter (repeatable)')
    parser.add_argument('--agent', metavar='NAME',
                        help='Agent name from agents.json (default: configured default_agent)')
    parser.add_argument('--agents', metavar='PATH',
                        help='Path to agents.json (default: <repo>/agents.json or bundled jochi/agents.json)')
    parser.add_argument('--resume', action='store_true', help='Resume an incomplete run')
    parser.add_argument('--dry-run', action='store_true', help='Validate and preview resolved workflow')
    parser.add_argument('--run-checks', action='store_true',
                        help='With --dry-run: run every check once, undo its writes, and report problems')
    parser.add_argument('--limit', type=int, help=f'Maximum passes (default: {DEFAULT_LIMIT})')
    parser.add_argument('--max-workers', type=int, default=1,
                        help='Maximum steps run concurrently in isolated working copies (default: 1)')
    parser.add_argument('--timeout', type=int, default=3600, help='Timeout for each agent session in seconds')
    parser.add_argument('--check-timeout', type=int, metavar='SECONDS',
                        help=f'Timeout for each check run, by the runner or through --run-check (default {DEFAULT_CHECK_TIMEOUT})')
    parser.add_argument('--run-check', metavar='COMMAND',
                        help="Run a step's check command for an agent and undo the files it writes")
    parser.add_argument('--stop', action='store_true',
                        help='Stop the run in this repository: its current pass is cancelled; continue with --resume')
    args = parser.parse_args(argv)
    if args.stop:
        try:
            path = workspace.stop_request_path(Path.cwd())
            path.write_text('stop\n', encoding='utf-8')
        except Stop as exc:
            print('jochi-loop stopped: ' + str(exc), file=sys.stderr)
            return 1
        print('Stop requested: the run cancels its current pass and stops. Continue later with --resume.')
        return 0
    if args.run_check is not None:
        try:
            timeout = args.check_timeout or check_timeout_from_env()
            return workspace.run_without_trace(
                Path.cwd(), args.run_check, timeout=timeout, groups=os.environ.get('JOCHI_GROUPS'),
            )
        except subprocess.TimeoutExpired:
            # Report it the way the runner's own check run does, so the agent sees the same finding.
            owner = os.environ.get('JOCHI_STEP')
            print(json.dumps([{
                **({'owner': owner} if owner else {}),
                'check': 'timeout',
                'reason': f'Check command timed out after {timeout}s: {args.run_check}',
            }]))
            print(f'jochi-loop: check timed out after {timeout}s; its writes were undone', file=sys.stderr)
            return 1
        except Stop as exc:
            print('jochi-loop stopped: ' + str(exc), file=sys.stderr)
            return 1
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
            check_timeout=args.check_timeout or DEFAULT_CHECK_TIMEOUT,
            max_workers=args.max_workers,
        )
        if args.run_checks and not args.dry_run:
            raise Stop('--run-checks is used with --dry-run')
        if args.dry_run:
            print(runner.dry_run(run_checks=args.run_checks))
            return 1 if runner.check_problems else 0
        state = runner.run()
    except Stop as exc:
        print('jochi-loop stopped: ' + str(exc), file=sys.stderr)
        return 1
    return 0 if state['stop_reason'] == 'complete' else 1


if __name__ == '__main__':
    raise SystemExit(main())
