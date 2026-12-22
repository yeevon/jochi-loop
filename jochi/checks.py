"""External check execution and the findings contract.

A step's check is a shell command run in the working directory. Exit code 0 means pass and is
authoritative; any other exit must print a JSON list of findings on stdout. Output that breaks
that contract becomes a single `check-output` finding so the run records it instead of crashing.

Owner rule: leading and trailing whitespace is trimmed from an owner, and an owner with whitespace
inside is a contract violation. A finding owned by a step id keeps it; any other owner, or none,
belongs to the active step, and a non-step-id name is kept as the finding's `label`. Names are
case-sensitive. Checks, and agent sessions, read the active step and its ancestors from
`JOCHI_STEP` and `JOCHI_ANCESTORS` (a JSON list).
"""
import hashlib
import json
import os
import subprocess

from jochi import processes
from jochi.workflow import loads_json


def failure_id(findings):
    """Stable across order. Hashes (owner, check) when check is present, else (owner, reason).

    A finding's label joins the key, so two tools reporting the same check name for one step stay
    distinct; findings without a label keep the key, and so the ids, they had before labels existed.
    """
    keys = sorted({
        (f['owner'], *([f['label']] if f.get('label') else []), f['check'] if f.get('check') else f['reason'])
        for f in findings
    })
    return hashlib.sha256(json.dumps(keys).encode()).hexdigest()[:12]


def step_env(step_id, ancestors):
    """The environment for a step's check and agent session, so both runs of a check see the same values."""
    return dict(os.environ, JOCHI_STEP=step_id, JOCHI_ANCESTORS=json.dumps(list(ancestors)))


def has_whitespace(name):
    return any(ch.isspace() for ch in name)


def run_check(workdir, step, *, timeout, step_ids, ancestors, should_stop=lambda: False):
    """Run the step's check in `workdir`; return (exit_code, findings). Exit code is authoritative.

    Raises processes.Cancelled when `should_stop()` becomes true while the check runs.
    """
    step_id = step['id']
    env = step_env(step_id, ancestors)
    try:
        result = processes.run_group(
            step['check'],
            shell=True,
            cwd=workdir,
            env=env,
            timeout=timeout,
            should_stop=should_stop,
        )
    except subprocess.TimeoutExpired:
        return 1, [{
            'owner': step_id,
            'check': 'timeout',
            'reason': f"Check command timed out after {timeout}s: {step['check']}",
        }]

    if result.returncode == 0:
        return 0, []

    return result.returncode, parse_check_findings(
        step_id, result.returncode, result.stdout, result.stderr, step_ids=step_ids
    )


def parse_check_findings(step_id, returncode, stdout, stderr, *, step_ids):
    """Turn a failing check's stdout into findings, or one `check-output` finding if it breaks the contract.

    The contract: a non-empty JSON list of objects with a non-empty `reason`, an optional non-empty
    `owner`, and an optional `check` (or its alias `id`; `check` wins). Owners are assigned by the
    module's owner rule.
    """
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
        if owner is not None and (not isinstance(owner, str) or not owner.strip()):
            return bad_output(f"finding[{idx}] 'owner' must be a non-empty string when present")
        if not isinstance(reason, str) or not reason.strip():
            return bad_output(f"finding[{idx}] missing non-empty 'reason'")
        if owner is not None:
            owner = owner.strip()
        # An owner with inner whitespace stays the owner, so the owner check halts the run on it.
        if owner in step_ids or (owner is not None and has_whitespace(owner)):
            finding = {'owner': owner, 'reason': reason}
        elif owner is None:
            finding = {'owner': step_id, 'reason': reason}
        else:
            finding = {'owner': step_id, 'label': owner, 'reason': reason}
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


def invalid_owners(step_id, ancestors, findings):
    """Return (bad_owners, allowed_owners): finding owners outside the step and its ancestors."""
    allowed = [step_id, *ancestors]
    allowed_set = set(allowed)
    bad = list(dict.fromkeys(f['owner'] for f in findings if f['owner'] not in allowed_set))
    return bad, allowed
