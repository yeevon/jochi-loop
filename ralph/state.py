"""Run state: where `.ralph/` lives, how it is persisted, scheduled, and validated on resume.

The state dict is the only thing carried between passes and between sessions, so loading
validates it fully before a resumed run trusts any of it.
"""
import json
import os
from pathlib import Path
import tempfile

from ralph.workflow import Stop, load_json

RALPH_DIR = Path('.ralph')
STATE = RALPH_DIR / 'state.json'
PROGRESS = RALPH_DIR / 'progress.md'
RUNS = RALPH_DIR / 'runs'


def new_step_state():
    return {
        'status': 'pending',
        'findings': [],
        'retrigger_findings': [],
        'attempt_history': [],
        'last_failure': None,
        'retrigger_failures': {},
    }


def new_run_state(run_id, workflow_ref, params, agent_name, branch, order):
    state = {
        'run_id': run_id,
        'workflow': workflow_ref,
        'params': dict(params),
        'agent': agent_name,
        'branch': branch,
        'step_id': None,
        'steps': {sid: new_step_state() for sid in order},
        'passes': 0,
        'stop_reason': None,
        'finished': False,
    }
    return state


def save_state(root, state):
    """Write state atomically (temp file in the same directory, then rename)."""
    path = Path(root) / STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        json.dump(state, stream, indent=2)
        stream.write('\n')
    os.replace(stream.name, path)


def load_state(root):
    """Return the saved state, None when absent; unreadable or duplicate-key JSON raises Stop."""
    path = Path(root) / STATE
    if not path.is_file():
        return None
    try:
        return load_json(path)
    except (OSError, ValueError) as exc:
        raise Stop(f'Unreadable state file {STATE}: {exc}') from exc


def ready_steps(state, workflow):
    """All non-passed step IDs in canonical topological order whose dependencies have passed."""
    steps_state = state['steps']
    steps_by_id = workflow['steps_by_id']
    return [
        sid
        for sid in workflow['order']
        if steps_state[sid]['status'] != 'passed'
        and all(steps_state[dep]['status'] == 'passed' for dep in steps_by_id[sid]['after'])
    ]


def next_ready_step(state, workflow):
    """First ready step ID in canonical topological order, or None when complete."""
    ready = ready_steps(state, workflow)
    return ready[0] if ready else None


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


def validate_steps_state(previous, resolved):
    """Reject a corrupted or graph-inconsistent saved state before resuming from it."""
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

        _validate_finding_list(entry.get('findings'), sid, f"steps[{sid!r}].findings")
        _validate_finding_list(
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

    ready = ready_steps(previous, resolved)
    if not ready:
        raise Stop(f'Inconsistent DAG state in {STATE}: all steps are passed on an unfinished run')

    if 'step_id' in previous:
        step_id = previous['step_id']
        if not isinstance(step_id, str) or step_id not in ready:
            raise Stop(f'Invalid or non-ready step_id {step_id!r} in {STATE}')


def prepare_resume_state(previous, resolved, agent_name):
    """Reset a validated saved state so the run can continue; return it.

    A `repeated` stop forgets failure memory, otherwise the first pass would stop again at once.
    """
    prev_stop = previous.get('stop_reason')
    if isinstance(prev_stop, str) and prev_stop.startswith('repeated '):
        for entry in previous['steps'].values():
            entry['last_failure'] = None
            entry['retrigger_failures'] = {}
    previous['steps'] = {sid: previous['steps'][sid] for sid in resolved['order']}
    previous['stop_reason'] = None
    previous['finished'] = False
    previous['agent'] = agent_name
    return previous
