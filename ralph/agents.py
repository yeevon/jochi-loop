"""Load, validate, and render declarative agents.json configurations.

An agent is only a command template, so any tool that reads a prompt can be driven without
the runner knowing which one it is.
"""
import os
from pathlib import Path
import re
import shutil
import string

from ralph.workflow import Stop, load_json, substitute

BUNDLED_AGENTS = Path(__file__).resolve().parent / 'agents.json'
ALLOWED_PLACEHOLDERS = ('workdir', 'prompt', 'prompt_file', 'message_file')
_AGENT_NAME = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_-]*$')


def extract_placeholders(template, *, context='agents'):
    """Validate placeholders in template and return the set of placeholder names used."""
    substitute(template, ALLOWED_PLACEHOLDERS, None, context=context)
    used = set()
    for _, field_name, _, _ in string.Formatter().parse(template):
        if field_name is not None:
            used.add(field_name)
    return used


def resolve_agents_path(root, spec=None):
    """Resolve agents config path: explicit --agents -> <target-repo>/agents.json -> bundled ralph/agents.json."""
    root_path = Path(root).resolve()
    if spec is not None:
        if not isinstance(spec, str) or not spec.strip():
            raise Stop('Agents config path must be a non-empty string')
        candidate = Path(spec)
        if candidate.is_absolute():
            resolved = candidate.resolve()
        elif (root_path / candidate).is_file():
            resolved = (root_path / candidate).resolve()
        elif candidate.is_file():
            resolved = candidate.resolve()
        else:
            resolved = (root_path / candidate).resolve()
        if not resolved.is_file():
            raise Stop(f'Agents config file not found: {spec}')
        return resolved

    repo_local = root_path / 'agents.json'
    if repo_local.is_file():
        return repo_local.resolve()

    if not BUNDLED_AGENTS.is_file():
        raise Stop(f'Bundled agents config file not found: {BUNDLED_AGENTS}')
    return BUNDLED_AGENTS


def load_agents(root, spec=None):
    """Resolve, load, and schema-validate an agents.json configuration file."""
    path = resolve_agents_path(root, spec)
    label = spec if spec is not None else str(path)
    try:
        data = load_json(path)
    except (OSError, ValueError) as exc:
        raise Stop(f'Invalid agents JSON in {label}: {exc}') from exc
    if not isinstance(data, dict):
        raise Stop(f'Agents config {label} must be a JSON object')

    raw_agents = data.get('agents')
    if not isinstance(raw_agents, dict) or not raw_agents:
        raise Stop("Agents config 'agents' must be a non-empty object")

    agents = {}
    for name, raw_entry in raw_agents.items():
        if not isinstance(name, str) or not _AGENT_NAME.match(name):
            raise Stop(f'Invalid agent name in agents config: {name!r}')
        if not isinstance(raw_entry, dict):
            raise Stop(f"Agent {name!r} entry must be a JSON object")

        raw_cmd = raw_entry.get('command')
        if not isinstance(raw_cmd, list) or not raw_cmd:
            raise Stop(f"Agent {name!r} 'command' must be a non-empty list of non-empty strings")
        command = []
        for idx, token in enumerate(raw_cmd):
            if not isinstance(token, str) or not token.strip():
                raise Stop(f"Agent {name!r} 'command[{idx}]' must be a non-empty string")
            extract_placeholders(token, context=f"agent {name!r} 'command[{idx}]'")
            command.append(token)

        exe_placeholders = extract_placeholders(command[0], context=f"agent {name!r} 'command[0]'")
        if exe_placeholders - {'workdir'}:
            bad = ', '.join(sorted(exe_placeholders - {'workdir'}))
            raise Stop(f"Agent {name!r} executable 'command[0]' cannot use placeholder(s): {bad}")

        if 'cwd' in raw_entry and raw_entry['cwd'] is not None:
            cwd = raw_entry['cwd']
            if not isinstance(cwd, str) or not cwd.strip():
                raise Stop(f"Agent {name!r} 'cwd' must be a non-empty string")
        else:
            cwd = '{workdir}'
        cwd_placeholders = extract_placeholders(cwd, context=f"agent {name!r} 'cwd'")
        if cwd_placeholders - {'workdir'}:
            bad = ', '.join(sorted(cwd_placeholders - {'workdir'}))
            raise Stop(f"Agent {name!r} 'cwd' cannot use placeholder(s): {bad}")

        agents[name] = {
            'command': command,
            'cwd': cwd,
        }

    default_agent = data.get('default_agent')
    if not isinstance(default_agent, str) or not default_agent.strip():
        raise Stop("Agents config 'default_agent' must be a non-empty string")
    if default_agent not in agents:
        available = ', '.join(agents)
        raise Stop(
            f"Agents config 'default_agent' {default_agent!r} is not defined in 'agents' "
            f'(available: {available})'
        )

    return {
        'path': path,
        'agents': agents,
        'default_agent': default_agent,
    }


def validate_agent_cwd(root, agent_name, entry):
    """Verify the selected agent's working directory exists and is a directory before pass 0."""
    root_path = Path(root).resolve()
    raw_cwd = substitute(
        entry['cwd'],
        ('workdir',),
        {'workdir': str(root_path)},
        context=f"agent {agent_name!r} 'cwd'",
    )
    candidate = Path(raw_cwd)
    target = Path(os.path.normpath(str(candidate if candidate.is_absolute() else (root_path / candidate))))
    if not target.is_dir():
        raise Stop(f"Agent {agent_name!r} working directory 'cwd' not found or not a directory: {raw_cwd}")
    return str(target)


def validate_agent_executable(root, agent_name, entry):
    """Verify the selected agent's working directory and executable before pass 0."""
    validate_agent_cwd(root, agent_name, entry)
    root_path = Path(root).resolve()
    exe = substitute(
        entry['command'][0],
        ('workdir',),
        {'workdir': str(root_path)},
        context=f"agent {agent_name!r} 'command[0]'",
    )
    if '/' in exe:
        candidate = Path(exe)
        target = Path(os.path.normpath(str(candidate if candidate.is_absolute() else (root_path / candidate))))
        if not (target.is_file() and os.access(target, os.X_OK)):
            raise Stop(f'Agent {agent_name!r} executable not found or not executable: {exe}')
        return str(target)

    resolved = shutil.which(exe)
    if not resolved:
        raise Stop(f'Agent {agent_name!r} executable not found on PATH: {exe}')
    return resolved


def render_agent_invocation(entry, values):
    """Render command list, cwd, and command placeholder set for one pass invocation."""
    workdir = Path(values['workdir']).resolve()
    command = []
    cmd_placeholders = set()
    for idx, token in enumerate(entry['command']):
        cmd_placeholders |= extract_placeholders(token, context=f"command[{idx}]")
        rendered = substitute(token, ALLOWED_PLACEHOLDERS, values, context=f"command[{idx}]")
        if idx == 0 and '/' in rendered:
            candidate = Path(rendered)
            if not candidate.is_absolute():
                rendered = os.path.normpath(str(workdir / candidate))
        command.append(rendered)
    raw_cwd = substitute(entry['cwd'], ALLOWED_PLACEHOLDERS, values, context='cwd')
    cwd_candidate = Path(raw_cwd)
    cwd = os.path.normpath(str(cwd_candidate if cwd_candidate.is_absolute() else (workdir / cwd_candidate)))
    return command, cwd, cmd_placeholders
