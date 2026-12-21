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


def parse_params(raw):
    """Parse CLI --param KEY=VALUE entries or validate a parameter mapping."""
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items()}
    params = {}
    for entry in raw:
        if not isinstance(entry, str) or '=' not in entry:
            raise Stop(f'Invalid --param {entry!r}: expected KEY=VALUE')
        key, _, value = entry.partition('=')
        if not key or not _PARAM_NAME.match(key):
            raise Stop(f'Invalid parameter name {key!r} in --param {entry!r}')
        if key in params:
            raise Stop(f'Duplicate --param {key!r}')
        params[key] = value
    return params


def substitute(template, declared, values=None, *, context='workflow'):
    """Validate and optionally substitute {name} placeholders in a workflow field."""
    declared_set = set(declared)
    pieces = []
    try:
        parsed = list(string.Formatter().parse(template))
    except ValueError as exc:
        raise Stop(f'Invalid placeholder syntax in {context} ({template!r}): {exc}') from exc
    for literal, field_name, format_spec, conversion in parsed:
        pieces.append(literal)
        if field_name is None:
            continue
        if not field_name or format_spec or conversion or not _PARAM_NAME.match(field_name):
            token = field_name or ''
            if conversion:
                token += f'!{conversion}'
            if format_spec:
                token += f':{format_spec}'
            raise Stop(f'Invalid placeholder {{{token}}} in {context}: {template!r}')
        if field_name not in declared_set:
            raise Stop(f'Unknown placeholder {{{field_name}}} in {context}: {template!r}')
        if values is not None:
            pieces.append(str(values[field_name]))
        else:
            pieces.append('{' + field_name + '}')
    return ''.join(pieces)


def substitute_known(text, values):
    """Substitute declared {param} tokens inside markdown prompt text while leaving other braces intact."""
    if not values:
        return text
    return _PLACEHOLDER_IN_TEXT.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), text)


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
        substitute(glob, parameters, None, context=f'protected[{idx}]')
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
        if 'agent' in raw_step:
            raise Stop(
                f"Step {step_id!r} cannot specify 'agent'; select one agent per run via --agent or agents.json"
            )

        prompt = _require_non_empty_str(raw_step.get('prompt'), f"Step {step_id!r} 'prompt'")
        substitute(prompt, parameters, None, context=f"step {step_id!r} 'prompt'")

        raw_writes = raw_step.get('writes')
        if not isinstance(raw_writes, list) or not raw_writes:
            raise Stop(f"Step {step_id!r} 'writes' must be a non-empty list of path globs")
        writes = []
        for w_idx, item in enumerate(raw_writes):
            glob = _require_non_empty_str(item, f"Step {step_id!r} 'writes[{w_idx}]'")
            substitute(glob, parameters, None, context=f"step {step_id!r} 'writes[{w_idx}]'")
            writes.append(glob)

        check = _require_non_empty_str(raw_step.get('check'), f"Step {step_id!r} 'check'")
        substitute(check, parameters, None, context=f"step {step_id!r} 'check'")

        step = dict(raw_step)
        step.update(id=step_id, prompt=prompt, writes=writes, check=check)
        steps.append(step)

    return {
        'parameters': parameters,
        'protected': protected,
        'steps': steps,
    }


def resolve_workflow(root, workflow, params):
    """Validate parameter values, resolve placeholders, and verify step prompt files exist."""
    declared = workflow['parameters']
    declared_set = set(declared)
    unknown = [k for k in params if k not in declared_set]
    if unknown:
        raise Stop(f"Unknown parameter(s): {', '.join(unknown)}")
    missing = [k for k in declared if k not in params]
    if missing:
        raise Stop(f"Missing required parameter(s): {', '.join(missing)}")

    ordered_params = {k: str(params[k]) for k in declared}
    resolved_protected = [
        substitute(glob, declared, ordered_params, context=f'protected[{idx}]')
        for idx, glob in enumerate(workflow['protected'])
    ]

    root_path = Path(root).resolve()
    resolved_steps = []
    for step in workflow['steps']:
        step_id = step['id']
        prompt_rel = substitute(step['prompt'], declared, ordered_params, context=f"step {step_id!r} 'prompt'")
        prompt_file = root_path / prompt_rel
        if not prompt_file.is_file():
            raise Stop(f'Missing prompt file for step {step_id!r}: {prompt_rel}')
        writes = [
            substitute(glob, declared, ordered_params, context=f"step {step_id!r} 'writes[{idx}]'")
            for idx, glob in enumerate(step['writes'])
        ]
        check = substitute(step['check'], declared, ordered_params, context=f"step {step_id!r} 'check'")
        resolved = dict(step)
        resolved.update(prompt=prompt_rel, writes=writes, check=check)
        resolved_steps.append(resolved)

    return {
        'parameters': list(declared),
        'params': ordered_params,
        'protected': resolved_protected,
        'steps': resolved_steps,
    }


def _compile_segment(segment):
    out = []
    i, length = 0, len(segment)
    while i < length:
        char = segment[i]
        if char == '*':
            out.append('[^/]*')
        elif char == '?':
            out.append('[^/]')
        elif char == '[':
            j = i + 1
            if j < length and segment[j] in ('!', '^'):
                j += 1
            if j < length and segment[j] == ']':
                j += 1
            while j < length and segment[j] != ']':
                j += 1
            if j < length:
                inner = segment[i + 1:j]
                if inner.startswith('!'):
                    inner = '^' + inner[1:]
                inner = inner.replace('\\', '\\\\')
                out.append(f'[{inner}]')
                i = j
            else:
                out.append(r'\[')
        else:
            out.append(re.escape(char))
        i += 1
    return ''.join(out)


def glob_to_regex(pattern):
    """Compile a segment-aware path glob (* within a segment, ** across nested directories)."""
    norm = pattern.strip().replace('\\', '/')
    while norm.startswith('./'):
        norm = norm[2:]
    norm = norm.strip('/')
    if not norm:
        return re.compile(r'^$')
    parts = [part for part in norm.split('/') if part and part != '.']
    collapsed = []
    for part in parts:
        if part == '**' and collapsed and collapsed[-1] == '**':
            continue
        collapsed.append(part)
    if collapsed == ['**']:
        return re.compile(r'^.+$')
    regex = ['^']
    for idx, part in enumerate(collapsed):
        is_first = idx == 0
        is_last = idx == len(collapsed) - 1
        if part == '**':
            if is_first:
                regex.append('(?:.+/)?')
            elif is_last:
                regex.append('/.+')
            else:
                regex.append('/(?:.+/)?')
        else:
            if idx > 0 and collapsed[idx - 1] != '**':
                regex.append('/')
            regex.append(_compile_segment(part))
    regex.append('$')
    return re.compile(''.join(regex))


def match_path(path, pattern):
    """Return True if a relative POSIX path matches the segment-aware glob pattern."""
    norm = str(path).replace('\\', '/')
    while norm.startswith('./'):
        norm = norm[2:]
    norm = norm.strip('/')
    return bool(glob_to_regex(pattern).match(norm))


def matches_any(path, patterns):
    """Return True if path matches at least one segment-aware glob pattern."""
    return any(match_path(path, pattern) for pattern in patterns)
