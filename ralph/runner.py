"""External Ralph loop. Start one fresh agent session per pass and decide continuation from external checks."""
import argparse
from datetime import datetime, timezone
from fnmatch import fnmatch
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from ralph.workflow import (
    Stop,
    load_json,
    loads_json,
    load_workflow,
    normalize_workflow_ref,
    parse_params,
    resolve_workflow,
)


def failure_id(findings):
    """Stable across order. Changes when any finding is fixed or added."""
    pairs = sorted({
        (f['owner'], f['check'] if f.get('check') else f['reason'])
        for f in findings
    })
    return hashlib.sha256(json.dumps(pairs).encode()).hexdigest()[:12]


class Runner:
    def __init__(self, root, *, codex='codex', limit=20, resume=False, timeout=3600, out=print):
        self.root = Path(root).resolve()
        self.codex = codex
        self.limit = limit
        self.resume = resume
        self.timeout = timeout
        self.out = out

    def invoke(self, text, label):
        """One fresh, non-resumed Codex session. Its final message is kept for the record only."""
        with tempfile.TemporaryDirectory() as tmp:
            last = Path(tmp) / 'last.md'
            command = [self.codex, 'exec', '-C', str(self.root), '-s', 'workspace-write', '-o', str(last), '-']
            try:
                subprocess.run(command, input=text, text=True, cwd=self.root, timeout=self.timeout,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:
                self.out(f'{label} timed out after {self.timeout}s')
            return last.read_text(encoding='utf-8') if last.is_file() else ''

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

