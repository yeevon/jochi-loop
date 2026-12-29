"""Run state: where `.jochi/` lives, how it is persisted, scheduled, and validated on resume.

The state dict is the only thing carried between passes and between sessions, so loading
validates it fully before a resumed run trusts any of it.
"""
import json
import os
from pathlib import Path
import tempfile

from jochi import checks
from jochi.checks import failure_id
from jochi.workflow import Stop, load_json

JOCHI_DIR = Path('.jochi')
STATE = JOCHI_DIR / 'state.json'
PROGRESS = JOCHI_DIR / 'progress.md'
RUNS = JOCHI_DIR / 'runs'
# F-09: a step whose passes fail with the same failure id this often since it last passed is cycling.
REPEAT_LIMIT = 3


def new_step_state():
    return {
        'status': 'pending',
        'findings': [],
        'retrigger_findings': [],
        'attempt_history': [],
        'last_failure': None,
        'retrigger_failures': {},
        'failure_counts': {},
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


def step_passes(state, step_id):
    """How many passes a step has had in this run, retriggers and resumes included."""
    return len(state['steps'][step_id]['attempt_history'])


def loop_count(state):
    """The run's loop: the most passes any one step has had.

    A review step that sends work back runs once per round, like the step it reviews, so it never
    raises the loop on its own; nothing needs to know which steps are reviews.
    """
    return max((step_passes(state, sid) for sid in state['steps']), default=0)


def steps_at_limit(state, workflow, limit):
    """Ready steps that have already had `limit` passes, in canonical order."""
    return [sid for sid in ready_steps(state, workflow) if step_passes(state, sid) >= limit]


def ready_batch(state, workflow, size):
    """Up to `size` ready step IDs in canonical topological order."""
    return ready_steps(state, workflow)[:size]


def _validate_finding_list(items, expected_owner, label):
    """`expected_owner` is None when the findings may belong to any step (attempt history)."""
    if not isinstance(items, list):
        raise Stop(f'Invalid state file {STATE}: {label} must be a list')
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            raise Stop(f'Invalid state file {STATE}: {label}[{idx}] must be an object')
        owner = item.get('owner')
        reason = item.get('reason')
        if not isinstance(owner, str) or not owner.strip():
            raise Stop(f"Invalid state file {STATE}: {label}[{idx}] missing non-empty 'owner'")
        if expected_owner is not None and owner != expected_owner:
            raise Stop(
                f'Invalid state file {STATE}: {label}[{idx}] owner {owner!r} '
                f'does not match step {expected_owner!r}'
            )
        if not isinstance(reason, str) or not reason.strip():
            raise Stop(f"Invalid state file {STATE}: {label}[{idx}] missing non-empty 'reason'")
        if 'label' in item and item['label'] is not None:
            if not isinstance(item['label'], str) or not item['label'] or checks.has_whitespace(item['label']):
                raise Stop(
                    f"Invalid state file {STATE}: {label}[{idx}] 'label' must be a non-empty string without whitespace"
                )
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
    start_ref = previous.get('start_ref', ['-'])  # absent in runs saved before it was recorded
    if not isinstance(start_ref, list) or not start_ref or not all(isinstance(a, str) and a for a in start_ref):
        raise Stop(f"Invalid state file {STATE}: 'start_ref' must be a non-empty list of strings")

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
            # Absent when the pass had none, and in runs saved before F-26.
            _validate_finding_list(rec.get('findings', []), None, f'steps[{sid!r}].attempt_history[{idx}].findings')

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

        counts = entry.get('failure_counts', {})  # absent in runs saved before F-09
        if not isinstance(counts, dict) or not all(
            isinstance(fid, str) and fid.strip() and not isinstance(n, bool) and isinstance(n, int) and n >= 1
            for fid, n in counts.items()
        ):
            raise Stop(
                f"Invalid state file {STATE}: steps[{sid!r}].failure_counts must map failure ids to counts >= 1"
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


def refuse_blocked_resume(root, previous):
    """Refuse to resume a run that stopped `blocked` while `blocked.json` is still present."""
    if previous.get('stop_reason') == 'blocked' and (Path(root) / 'blocked.json').exists():
        raise Stop(
            f"Run {previous['run_id']} stopped on blocked.json; "
            'resolve the blocker and remove blocked.json before resuming'
        )


def prepare_resume_state(previous, resolved, agent_name):
    """Reset a validated saved state so the run can continue; return it.

    A `repeated` stop forgets failure memory, otherwise the first pass would stop again at once.
    """
    prev_stop = previous.get('stop_reason')
    for entry in previous['steps'].values():
        entry.setdefault('failure_counts', {})
    if isinstance(prev_stop, str) and prev_stop.startswith('repeated '):
        for entry in previous['steps'].values():
            entry['last_failure'] = None
            entry['retrigger_failures'] = {}
            entry['failure_counts'] = {}
    previous['steps'] = {sid: previous['steps'][sid] for sid in resolved['order']}
    previous['stop_reason'] = None
    previous['finished'] = False
    previous['agent'] = agent_name
    return previous


def apply_check_result(state, workflow, step_id, guard_findings, check_findings):
    """Record one pass's outcome on `state`; return (outcome, log_failure, notice).

    Mutates only `state`. `notice` is the check-contract message the caller should print, else None.
    """
    if guard_findings:
        result = _tainted_pass(state, step_id, guard_findings, check_findings)
    elif not check_findings:
        return _clean_pass(state, workflow, step_id)
    else:
        bad_owners, allowed = checks.invalid_owners(step_id, workflow['ancestors'][step_id], check_findings)
        if bad_owners:
            return _contract_halt(state, step_id, bad_owners, allowed)
        result = _failed_check(state, workflow, step_id, check_findings)
    # F-09: the back-to-back rules miss a cycle (A, B, A, B, ...); count each failure since the step
    # last passed. Retriggers do not reset the count, because a reviewer is reset on every round.
    outcome = result[0]
    counts = state['steps'][step_id]['failure_counts']
    counts[outcome] = counts.get(outcome, 0) + 1
    if counts[outcome] >= REPEAT_LIMIT and not state['stop_reason']:
        state['stop_reason'] = f'repeated {outcome}'
    return result


def earlier_findings(state, step_id):
    """(pass, reporter, finding) for every finding `step_id` reported or was sent in this run, oldest first (F-26)."""
    return sorted(
        (
            (record['pass'], reporter, item)
            for reporter, entry in state['steps'].items()
            for record in entry['attempt_history']
            for item in record.get('findings', [])
            if step_id in (reporter, item['owner'])
        ),
        key=lambda found: found[0],
    )


def recurring_failure(state, fid):
    """Return (step_id, count) for the step that failed with `fid` REPEAT_LIMIT times, else None."""
    for sid, entry in state['steps'].items():
        count = entry['failure_counts'].get(fid, 0)
        if count >= REPEAT_LIMIT:
            return sid, count
    return None


def repeated_findings(state, fid):
    """Return (owner, reporter, findings) for the findings behind a `repeated <fid>` stop, else None (F-25).

    `reporter` is the step whose check sent them back to `owner`, or `owner` itself.
    """
    for sid, entry in state['steps'].items():
        if entry['retrigger_findings'] and failure_id(entry['retrigger_findings']) == fid:
            reporter = next((r for r, f in entry['retrigger_failures'].items() if f == fid), sid)
            return sid, reporter, entry['retrigger_findings']
        if entry['findings'] and failure_id(entry['findings']) == fid:
            return sid, sid, entry['findings']
    return None


def _tainted_pass(state, step_id, guard_findings, check_findings):
    # A path or blocker violation never retriggers upstream: only self-owned findings are kept.
    step_state = state['steps'][step_id]
    self_findings = guard_findings + [f for f in check_findings if f['owner'] == step_id]
    step_state['status'] = 'needs_retry'
    step_state['findings'] = self_findings
    self_fid = failure_id(self_findings)
    if self_fid == step_state['last_failure']:
        state['stop_reason'] = f'repeated {self_fid}'
    else:
        step_state['last_failure'] = self_fid
    return self_fid, self_fid, None


def _clean_pass(state, workflow, step_id):
    step_state = state['steps'][step_id]
    for anc in workflow['ancestors'][step_id]:
        state['steps'][anc]['retrigger_failures'].pop(step_id, None)
    step_state['status'] = 'passed'
    step_state['findings'] = []
    step_state['retrigger_findings'] = []
    step_state['last_failure'] = None
    step_state['failure_counts'] = {}
    return 'pass', None, None


def _contract_halt(state, step_id, bad_owners, allowed):
    message = (
        f"Invalid finding owner(s) from step {step_id!r} check: {', '.join(map(repr, bad_owners))} "
        f"(allowed step ids: {', '.join(allowed)}; any other owner must have no whitespace inside)"
    )
    state['steps'][step_id]['findings'] = [{
        'owner': step_id,
        'check': 'check-contract',
        'reason': message,
    }]
    state['stop_reason'] = 'check contract'
    return 'check-contract', f'check-contract ({message})', message


def _failed_check(state, workflow, step_id, check_findings):
    step_state = state['steps'][step_id]
    ancestors = workflow['ancestors'][step_id]
    by_owner = {}
    for item in check_findings:
        by_owner.setdefault(item['owner'], []).append(item)
    for anc in ancestors:
        if anc not in by_owner:
            state['steps'][anc]['retrigger_failures'].pop(step_id, None)

    upstream_owners = [anc for anc in ancestors if anc in by_owner]
    self_findings = by_owner.get(step_id, [])
    pass_failure = failure_id(check_findings)

    if not upstream_owners:
        step_state['status'] = 'needs_retry'
        step_state['findings'] = self_findings
        self_fid = failure_id(self_findings)
        if self_fid == step_state['last_failure']:
            state['stop_reason'] = f'repeated {self_fid}'
        else:
            step_state['last_failure'] = self_fid
        return pass_failure, pass_failure, None

    invalidated = set()
    for upstream in upstream_owners:
        invalidated.update(workflow['descendants'][upstream])
    upstream_set = set(upstream_owners)

    for upstream in upstream_owners:
        up_state = state['steps'][upstream]
        up_state['status'] = 'needs_retry'
        up_state['retrigger_findings'] = by_owner[upstream]
        up_state['findings'] = []
        up_state['last_failure'] = None

    for dep_id in workflow['order']:
        if dep_id not in invalidated or dep_id in upstream_set:
            continue
        dep_state = state['steps'][dep_id]
        if dep_id == step_id and self_findings:
            dep_state['status'] = 'needs_retry'
            dep_state['findings'] = self_findings
        else:
            dep_state['status'] = 'pending'
            dep_state['findings'] = []
            dep_state['retrigger_findings'] = []
            dep_state['last_failure'] = None
        dep_state['retrigger_failures'] = {}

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
    return pass_failure, pass_failure, None
