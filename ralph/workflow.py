"""Load, validate, and resolve declarative workflow.json files."""
import json
from pathlib import Path
import re
import string


class Stop(Exception):
    """End the run with a stop reason."""


_PARAM_NAME = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
_PLACEHOLDER_IN_TEXT = re.compile(r'\{([A-Za-z_][A-Za-z0-9_]*)\}')


def _no_duplicate_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f'Duplicate JSON key: {key!r}')
        obj[key] = value
    return obj


def loads_json(text):
    """Parse JSON while rejecting duplicate object keys."""
    return json.loads(text, object_pairs_hook=_no_duplicate_keys)


def load_json(path):
    """Read and parse a UTF-8 JSON file, rejecting duplicate keys."""
    return loads_json(Path(path).read_text(encoding='utf-8'))


def normalize_workflow_ref(root, spec):
    """Normalize a workflow path relative to root when inside root, else absolute."""
    root_path = Path(root).resolve()
    candidate = Path(spec)
    resolved = (candidate if candidate.is_absolute() else root_path / candidate).resolve()
    try:
        return resolved.relative_to(root_path).as_posix()
    except ValueError:
        return str(resolved)


def _require_non_empty_str(value, label):
    if not isinstance(value, str) or not value.strip():
        raise Stop(f'{label} must be a non-empty string')
    return value


def load_workflow(root, spec='workflow.json'):
    """Load and schema-validate a workflow.json file."""
    root_path = Path(root).resolve()
    candidate = Path(spec)
    path = (candidate if candidate.is_absolute() else root_path / candidate).resolve()
    if not path.is_file():
        raise Stop(f'Workflow file not found: {spec}')
    try:
        data = load_json(path)
    except (OSError, ValueError) as exc:
        raise Stop(f'Invalid workflow JSON in {spec}: {exc}') from exc
    if not isinstance(data, dict):
        raise Stop(f'Workflow {spec} must be a JSON object')

    raw_params = data.get('parameters', [])
    if not isinstance(raw_params, list):
        raise Stop("Workflow 'parameters' must be a list of parameter names")
    parameters = []
    seen_params = set()
    for item in raw_params:
        if not isinstance(item, str) or not _PARAM_NAME.match(item):
            raise Stop(f'Invalid parameter name in workflow: {item!r}')
        if item in seen_params:
            raise Stop(f'Duplicate parameter name in workflow: {item!r}')
        seen_params.add(item)
        parameters.append(item)

    raw_protected = data.get('protected', [])
    if not isinstance(raw_protected, list):
        raise Stop("Workflow 'protected' must be a list of path globs")
    protected = []
    for idx, item in enumerate(raw_protected):
        glob = _require_non_empty_str(item, f"Workflow 'protected[{idx}]'")
        protected.append(glob)

    raw_steps = data.get('steps')
    if not isinstance(raw_steps, list) or not raw_steps:
        raise Stop("Workflow 'steps' must be a non-empty list of step objects")

    steps = []
    seen_ids = set()
    for idx, raw_step in enumerate(raw_steps):
        if not isinstance(raw_step, dict):
            raise Stop(f"Workflow 'steps[{idx}]' must be an object")
        step_id = _require_non_empty_str(raw_step.get('id'), f"Workflow 'steps[{idx}].id'")
        if step_id in seen_ids:
            raise Stop(f'Duplicate step id in workflow: {step_id!r}')
        seen_ids.add(step_id)

        prompt = _require_non_empty_str(raw_step.get('prompt'), f"Step {step_id!r} 'prompt'")

        raw_writes = raw_step.get('writes')
        if not isinstance(raw_writes, list) or not raw_writes:
            raise Stop(f"Step {step_id!r} 'writes' must be a non-empty list of path globs")
        writes = []
        for w_idx, item in enumerate(raw_writes):
            glob = _require_non_empty_str(item, f"Step {step_id!r} 'writes[{w_idx}]'")
            writes.append(glob)

        check = _require_non_empty_str(raw_step.get('check'), f"Step {step_id!r} 'check'")

        step = dict(raw_step)
        step.update(id=step_id, prompt=prompt, writes=writes, check=check)
        steps.append(step)

    return {
        'parameters': parameters,
        'protected': protected,
        'steps': steps,
    }

