"""Load, validate, and resolve declarative workflow.json files.

Base of the import graph. Also holds `Stop` (the user-facing error), strict JSON loading, and
segment-aware path globs, because every other module needs them.
"""
import heapq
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


def unknown_placeholders(text, values):
    """Placeholder-shaped `{name}` tokens in prompt text that `values` does not define, in order (F-24)."""
    return list(dict.fromkeys(m.group(1) for m in _PLACEHOLDER_IN_TEXT.finditer(text) if m.group(1) not in values))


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

    # F-02: a computed parameter's value is the one line its command prints when the run starts.
    raw_computed = data.get('computed', {})
    if not isinstance(raw_computed, dict):
        raise Stop("Workflow 'computed' must be an object mapping parameter names to shell commands")
    computed = {}
    for name, command in raw_computed.items():
        if not _PARAM_NAME.match(name):
            raise Stop(f'Invalid computed parameter name in workflow: {name!r}')
        if name in seen_params:
            raise Stop(f'Computed parameter {name!r} is also listed in parameters')
        command = _require_non_empty_str(command, f'Computed parameter {name!r}')
        # Only parameters and earlier computed parameters are known when this command runs.
        substitute(command, [*parameters, *computed], None, context=f'computed parameter {name!r}')
        computed[name] = command
    names = [*parameters, *computed]

    raw_protected = data.get('protected', [])
    if not isinstance(raw_protected, list):
        raise Stop("Workflow 'protected' must be a list of path globs")
    protected = []
    for idx, item in enumerate(raw_protected):
        glob = _require_non_empty_str(item, f"Workflow 'protected[{idx}]'")
        substitute(glob, names, None, context=f'protected[{idx}]')
        protected.append(glob)

    # F-06: write paths shared by several steps are named once and referenced as `@name` in `writes`.
    raw_groups = data.get('write_groups', {})
    if not isinstance(raw_groups, dict):
        raise Stop("Workflow 'write_groups' must be an object mapping group names to lists of path globs")
    write_groups = {}
    for name, items in raw_groups.items():
        if not _PARAM_NAME.match(name):
            raise Stop(f'Invalid write group name in workflow: {name!r}')
        if not isinstance(items, list) or not items:
            raise Stop(f"Write group {name!r} must be a non-empty list of path globs")
        globs = []
        for g_idx, item in enumerate(items):
            glob = _require_non_empty_str(item, f"Write group {name!r}[{g_idx}]")
            if glob.startswith('@'):
                raise Stop(f'Write group {name!r} cannot include another group ({glob})')
            globs.append(glob)
        write_groups[name] = globs
    used_groups = set()

    raw_steps = data.get('steps')
    if not isinstance(raw_steps, list) or not raw_steps:
        raise Stop("Workflow 'steps' must be a non-empty list of step objects")

    steps = []
    seen_ids = set()
    for idx, raw_step in enumerate(raw_steps):
        if not isinstance(raw_step, dict):
            raise Stop(f"Workflow 'steps[{idx}]' must be an object")
        step_id = _require_non_empty_str(raw_step.get('id'), f"Workflow 'steps[{idx}].id'")
        # Check findings name steps by id, and an owner with whitespace is rejected.
        if any(ch.isspace() for ch in step_id):
            raise Stop(f'Step id {step_id!r} must not contain whitespace')
        if step_id in seen_ids:
            raise Stop(f'Duplicate step id in workflow: {step_id!r}')
        seen_ids.add(step_id)
        if 'agent' in raw_step:
            raise Stop(
                f"Step {step_id!r} cannot specify 'agent'; select one agent per run via --agent or agents.json"
            )

        # F-03: per-step values, used like parameters in this step's prompt, run, writes and check.
        raw_vars = raw_step.get('vars', {})
        if not isinstance(raw_vars, dict):
            raise Stop(f"Step {step_id!r} 'vars' must be an object mapping names to string values")
        step_vars = {}
        for name, value in raw_vars.items():
            if not _PARAM_NAME.match(name):
                raise Stop(f"Invalid variable name {name!r} in step {step_id!r} 'vars'")
            if name in names:
                raise Stop(f"Step {step_id!r} variable {name!r} has the same name as a workflow parameter")
            if not isinstance(value, str):
                raise Stop(f"Step {step_id!r} variable {name!r} must be a string")
            # F-23: a value may use parameters and computed parameters, filled in when the run resolves.
            substitute(value, names, None, context=f"step {step_id!r} variable {name!r}")
            step_vars[name] = value
        step_names = [*names, *step_vars]

        # F-07/F-08: an agent step has a `prompt`; a command step has a `run` command and no agent session.
        if ('prompt' in raw_step) == ('run' in raw_step):
            raise Stop(f"Step {step_id!r} needs exactly one of 'prompt' (an agent step) or 'run' (a command step)")
        prompt = run = None
        if 'prompt' in raw_step:
            prompt = _require_non_empty_str(raw_step['prompt'], f"Step {step_id!r} 'prompt'")
            substitute(prompt, step_names, None, context=f"step {step_id!r} 'prompt'")
        else:
            run = _require_non_empty_str(raw_step['run'], f"Step {step_id!r} 'run'")
            substitute(run, step_names, None, context=f"step {step_id!r} 'run'")

        raw_writes = raw_step.get('writes')
        if not isinstance(raw_writes, list) or not raw_writes:
            raise Stop(f"Step {step_id!r} 'writes' must be a non-empty list of path globs")
        writes = []
        for w_idx, item in enumerate(raw_writes):
            glob = _require_non_empty_str(item, f"Step {step_id!r} 'writes[{w_idx}]'")
            if glob.startswith('@'):
                group = glob[1:]
                if group not in write_groups:
                    known = ', '.join(write_groups) or 'none'
                    raise Stop(f"Step {step_id!r} 'writes[{w_idx}]' names unknown write group {glob!r} (defined: {known})")
                used_groups.add(group)
                for g_idx, group_glob in enumerate(write_groups[group]):
                    substitute(group_glob, step_names, None,
                               context=f"write group {group!r}[{g_idx}] (used by step {step_id!r})")
                    if group_glob not in writes:
                        writes.append(group_glob)
                continue
            substitute(glob, step_names, None, context=f"step {step_id!r} 'writes[{w_idx}]'")
            if glob not in writes:
                writes.append(glob)

        check = None  # optional for a command step, whose own exit code and findings already judge it
        if prompt is not None or 'check' in raw_step:
            check = _require_non_empty_str(raw_step.get('check'), f"Step {step_id!r} 'check'")
            substitute(check, step_names, None, context=f"step {step_id!r} 'check'")

        if 'after' in raw_step:
            raw_after = raw_step['after']
            if not isinstance(raw_after, list):
                raise Stop(f"Step {step_id!r} 'after' must be a list of step ids")
        else:
            raw_after = []
        after = []
        seen_after = set()
        for a_idx, dep in enumerate(raw_after):
            dep_id = _require_non_empty_str(dep, f"Step {step_id!r} 'after[{a_idx}]'")
            if dep_id in seen_after:
                raise Stop(f"Duplicate dependency {dep_id!r} in step {step_id!r} 'after'")
            seen_after.add(dep_id)
            after.append(dep_id)

        step = dict(raw_step)
        step.update(id=step_id, vars=step_vars, prompt=prompt, run=run, writes=writes, check=check, after=after)
        steps.append(step)

    unused = [name for name in write_groups if name not in used_groups]
    if unused:
        # Most likely a typo or a forgotten reference, which would leave a step unable to write its files.
        raise Stop(f"Write group(s) not used by any step: {', '.join(unused)}")

    graph = _build_dependency_graph(steps)
    return {
        'parameters': parameters,
        'computed': computed,
        'protected': protected,
        'steps': steps,
        **graph,
    }


def _build_dependency_graph(steps):
    """Validate step 'after' references/cycles and compute topological metadata."""
    steps_by_id = {step['id']: step for step in steps}
    decl_index = {step['id']: idx for idx, step in enumerate(steps)}
    dependents = {step['id']: [] for step in steps}
    in_degree = {}

    for step in steps:
        sid = step['id']
        for dep in step['after']:
            if dep not in steps_by_id:
                raise Stop(f"Step {sid!r} depends on unknown step {dep!r} in 'after'")
            dependents[dep].append(sid)
        in_degree[sid] = len(step['after'])

    ready_heap = [
        (decl_index[step['id']], step['id'])
        for step in steps
        if in_degree[step['id']] == 0
    ]
    heapq.heapify(ready_heap)

    order = []
    while ready_heap:
        _, sid = heapq.heappop(ready_heap)
        order.append(sid)
        for child in dependents[sid]:
            in_degree[child] -= 1
            if in_degree[child] == 0:
                heapq.heappush(ready_heap, (decl_index[child], child))

    if len(order) < len(steps):
        remaining = {step['id'] for step in steps if in_degree[step['id']] > 0}
        curr = min(remaining, key=lambda s: decl_index[s])
        walk = []
        pos = {}
        while curr not in pos:
            pos[curr] = len(walk)
            walk.append(curr)
            curr = next(dep for dep in steps_by_id[curr]['after'] if dep in remaining)
        cycle_nodes = list(reversed(walk[pos[curr]:]))
        anchor = min(range(len(cycle_nodes)), key=lambda i: decl_index[cycle_nodes[i]])
        rotated = cycle_nodes[anchor:] + cycle_nodes[:anchor]
        chain = ' -> '.join([*rotated, rotated[0]])
        raise Stop(f'Dependency cycle detected in workflow: {chain}')

    anc_sets = {}
    for sid in order:
        anc = set()
        for dep in steps_by_id[sid]['after']:
            anc.add(dep)
            anc.update(anc_sets[dep])
        anc_sets[sid] = anc

    ancestors = {sid: [u for u in order if u in anc_sets[sid]] for sid in order}
    descendants = {sid: [v for v in order if sid in anc_sets[v]] for sid in order}
    return {
        'order': order,
        'steps_by_id': steps_by_id,
        'ancestors': ancestors,
        'descendants': descendants,
    }


def resolve_workflow(root, workflow, params, compute=None):
    """Validate parameter values, resolve placeholders, and verify step prompt files exist.

    `compute(name, command)` returns a computed parameter's value; `command` has its placeholders filled.
    Only a workflow with `computed` parameters needs it.
    """
    declared = workflow['parameters']
    declared_set = set(declared)
    passed_computed = [k for k in params if k in workflow['computed']]
    if passed_computed:
        raise Stop(f"Parameter(s) computed by the workflow, not passed with --param: {', '.join(passed_computed)}")
    unknown = [k for k in params if k not in declared_set]
    if unknown:
        raise Stop(f"Unknown parameter(s): {', '.join(unknown)}")
    missing = [k for k in declared if k not in params]
    if missing:
        raise Stop(f"Missing required parameter(s): {', '.join(missing)}")

    ordered_params = {k: str(params[k]) for k in declared}
    values = dict(ordered_params)
    computed = {}
    for name, command in workflow['computed'].items():
        computed[name] = values[name] = compute(
            name, substitute(command, list(values), values, context=f'computed parameter {name!r}'),
        )
    names = list(values)
    resolved_protected = [
        substitute(glob, names, values, context=f'protected[{idx}]')
        for idx, glob in enumerate(workflow['protected'])
    ]

    root_path = Path(root).resolve()
    resolved_steps = []
    for step in workflow['steps']:
        step_id = step['id']
        step_vars = {
            name: substitute(value, names, values, context=f"step {step_id!r} variable {name!r}")
            for name, value in step['vars'].items()
        }
        step_values = {**values, **step_vars}
        step_names = list(step_values)
        prompt_rel = run = None
        if step['prompt'] is not None:
            prompt_rel = substitute(step['prompt'], step_names, step_values, context=f"step {step_id!r} 'prompt'")
            if not (root_path / prompt_rel).is_file():
                raise Stop(f'Missing prompt file for step {step_id!r}: {prompt_rel}')
        else:
            run = substitute(step['run'], step_names, step_values, context=f"step {step_id!r} 'run'")
        writes = [
            substitute(glob, step_names, step_values, context=f"step {step_id!r} 'writes[{idx}]'")
            for idx, glob in enumerate(step['writes'])
        ]
        check = None
        if step['check'] is not None:
            check = substitute(step['check'], step_names, step_values, context=f"step {step_id!r} 'check'")
        resolved = dict(step)
        resolved.update(vars=step_vars, prompt=prompt_rel, run=run, writes=writes, check=check, after=list(step['after']))
        resolved_steps.append(resolved)

    return {
        'parameters': list(declared),
        'params': ordered_params,
        'computed': computed,
        'protected': resolved_protected,
        'steps': resolved_steps,
        'order': list(workflow['order']),
        'steps_by_id': {step['id']: step for step in resolved_steps},
        'ancestors': {sid: list(deps) for sid, deps in workflow['ancestors'].items()},
        'descendants': {sid: list(deps) for sid, deps in workflow['descendants'].items()},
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


def _glob_segments(pattern):
    norm = pattern.strip().replace('\\', '/')
    segments = [part for part in norm.split('/') if part and part != '.']
    collapsed = []
    for part in segments:
        if part == '**' and collapsed and collapsed[-1] == '**':
            continue
        collapsed.append(part)
    return collapsed


def has_wildcard(segment):
    return any(char in segment for char in '*?[')


def writes_may_overlap(first, second):
    """Conservatively decide whether two resolved globs could match the same path.

    Errs toward True: a false "overlap" refuses a workflow, a false "disjoint" would let two
    concurrent steps write one file.
    """
    a, b = _glob_segments(first), _glob_segments(second)
    if '**' not in a and '**' not in b:
        if len(a) != len(b):
            return False
        return not any(
            not has_wildcard(x) and not has_wildcard(y) and x != y for x, y in zip(a, b)
        )

    def literal_prefix(segments):
        prefix = []
        for segment in segments:
            if has_wildcard(segment):
                break
            prefix.append(segment)
        return prefix

    pa, pb = literal_prefix(a), literal_prefix(b)
    return all(x == y for x, y in zip(pa, pb))


def concurrent_pairs(workflow):
    """Step pairs, in canonical order, where neither step is an ancestor of the other."""
    order = workflow['order']
    ancestors = workflow['ancestors']
    return [
        (first, second)
        for idx, first in enumerate(order)
        for second in order[idx + 1:]
        if first not in ancestors[second] and second not in ancestors[first]
    ]


def concurrent_groups(workflow):
    """Groups of two or more steps linked by possible concurrency, in canonical order."""
    parent = {sid: sid for sid in workflow['order']}

    def find(sid):
        while parent[sid] != sid:
            parent[sid] = parent[parent[sid]]
            sid = parent[sid]
        return sid

    for first, second in concurrent_pairs(workflow):
        parent[find(second)] = find(first)
    groups = {}
    for sid in workflow['order']:
        groups.setdefault(find(sid), []).append(sid)
    return [members for members in groups.values() if len(members) > 1]


def refuse_overlapping_writes(workflow, exempt=()):
    """Raise Stop when two possibly concurrent steps have `writes` globs that may overlap."""
    steps = workflow['steps_by_id']
    for first, second in concurrent_pairs(workflow):
        for glob_a in steps[first]['writes']:
            for glob_b in steps[second]['writes']:
                if glob_a in exempt or glob_b in exempt:
                    continue
                if writes_may_overlap(glob_a, glob_b):
                    raise Stop(
                        f'Steps {first!r} and {second!r} may run concurrently but their writes '
                        f'may overlap: {glob_a!r} and {glob_b!r}'
                    )
