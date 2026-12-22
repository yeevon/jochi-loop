"""External check execution and the findings contract.

A step's check is a shell command run in the working directory. Exit code 0 means pass and is
authoritative; any other exit must print a JSON list of findings on stdout. Output that breaks
that contract becomes a single `check-output` finding so the run records it instead of crashing.
"""
import hashlib
import json
import subprocess

from ralph.workflow import loads_json


def failure_id(findings):
    """Stable across order. Hashes (owner, check) when check is present, else (owner, reason)."""
    pairs = sorted({
        (f['owner'], f['check'] if f.get('check') else f['reason'])
        for f in findings
    })
    return hashlib.sha256(json.dumps(pairs).encode()).hexdigest()[:12]


def run_check(workdir, step, *, timeout):
    """Run the step's check in `workdir`; return (exit_code, findings). Exit code is authoritative."""
    step_id = step['id']
    try:
        result = subprocess.run(
            step['check'],
            shell=True,
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=timeout,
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
        step_id, result.returncode, result.stdout, result.stderr
    )


def parse_check_findings(step_id, returncode, stdout, stderr):
    """Turn a failing check's stdout into findings, or one `check-output` finding if it breaks the contract.

    The contract: a non-empty JSON list of objects with non-empty `owner` and `reason`, and an
    optional `check` (or its alias `id`; `check` wins).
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


def invalid_owners(step_id, ancestors, findings):
    """Return (bad_owners, allowed_owners): finding owners outside the step and its ancestors."""
    allowed = [step_id, *ancestors]
    allowed_set = set(allowed)
    bad = list(dict.fromkeys(f['owner'] for f in findings if f['owner'] not in allowed_set))
    return bad, allowed
