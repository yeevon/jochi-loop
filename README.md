# jochi-loop

A generic, agent-agnostic workflow runner. You describe work as a DAG of steps in `workflow.json`; the runner starts one fresh agent session per pass, then decides whether to retry, advance, retrigger an upstream step, or stop based only on an **external check command**. The agent's own claim of success never counts.

The runner knows nothing about your domain. Its entire contract with a target repository is `workflow.json`, the agent configuration, and the check commands you write. Run state lives in the target repository under `.ralph/`, committed on a `ralph/<run_id>` branch; `jochi-loop` itself stores no runtime state. (The package and CLI keep the name `ralph`.)

## Quick start

From inside a target git repository with a clean working tree:

```bash
path/to/jochi-loop/tools/ralph --param item=lantern --dry-run   # validate and preview
path/to/jochi-loop/tools/ralph --param item=lantern             # run
path/to/jochi-loop/tools/ralph --resume                         # continue a stopped run
```

Bundled examples to copy from: `examples/two-step/` (linear) and `examples/diamond/` (one root, two parallel specialists, one reviewer that can retrigger either).

## CLI

`tools/ralph [options]` (runs `python3 -m ralph.runner` with this repository on `PYTHONPATH`).

| Flag | Meaning |
| --- | --- |
| `--workflow PATH` | Workflow file (default `workflow.json`). |
| `--param KEY=VALUE` | Named parameter; repeatable. Must match the workflow's `parameters`. |
| `--agent NAME` | Agent from the agents config (default: its `default_agent`). |
| `--agents PATH` | Agents config file (see precedence below). |
| `--resume` | Resume the unfinished run saved in `.ralph/state.json`. |
| `--dry-run` | Validate everything and print the resolved plan; changes nothing. |
| `--limit N` | Maximum passes for this invocation's run (default 20, minimum 1). |
| `--timeout SECONDS` | Timeout for each agent session and each check command (default 3600). |

Exit codes: `0` when the run completes; `1` when it stops for any other reason (limit, repeated failure, blocker, protected-path edit, check contract violation) or fails validation. Errors print `Ralph stopped: <reason>` to stderr.

A run refuses to start on a dirty working tree and refuses to start while an unfinished run exists (use `--resume`). `--resume` may be given a different `--agent`, which makes cross-agent handoff a normal operation; conflicting `--workflow` or `--param` values are rejected.

## `workflow.json`

```json
{
  "parameters": ["item"],
  "protected": ["checks/**", "prompts/**", "workflow.json"],
  "steps": [
    {
      "id": "spec",
      "prompt": "prompts/spec.md",
      "writes": ["out/{item}/spec.json"],
      "check": "python3 checks/check_spec.py out/{item}/spec.json {item}"
    },
    {
      "id": "summary",
      "after": ["spec"],
      "prompt": "prompts/summary.md",
      "writes": ["out/{item}/summary.md"],
      "check": "python3 checks/check_summary.py out/{item}/spec.json out/{item}/summary.md"
    }
  ]
}
```

- `parameters`: names you must supply with `--param`. `{name}` placeholders are substituted in `protected`, `writes`, `check`, and prompt files. Unknown placeholders are rejected before any pass runs.
- `protected`: path globs the agent may never touch. `.ralph/**` is always protected.
- `steps[].id`: unique step name. `prompt`: instructions file (relative to the repository root). `writes`: the only paths this step may change (plus a root `blocked.json`). `check`: a shell command run from the repository root after every pass.
- `steps[].after` (optional): step IDs that must pass first. Omitting it everywhere gives a linear workflow in declared order. Steps run one at a time in topological order, ties broken by declaration order. Cycles and unknown IDs are rejected.
- Globs are segment-aware: `*` stays within one path segment, `**` crosses directories.

### Enforcement after every pass

Edits outside the step's `writes` are reverted and reported as a `paths` finding; the pass fails. Any edit to a protected path reverts everything and halts the run (`checks modified`). The runner then makes exactly one commit per pass with the subject `ralph <run_id> <step> pass <n> <outcome>`.

### Retriggering

A downstream step's check may report findings owned by one of its ancestors. The runner marks that ancestor `needs_retry` with those findings, resets its descendants, and reruns it, so a reviewer step can send work back to the specialist at fault without rerunning unrelated siblings. The same failure repeating (same owner and check) stops the run as `repeated <id>`.

## Check commands and the findings contract

The check command's **exit code is authoritative**: `0` passes the step, anything else fails it. On failure it must print a JSON list on stdout:

```json
[{"owner": "summary", "check": "length", "reason": "Summary is empty"}]
```

- `owner` (non-empty string): the step that must fix it: the active step or one of its ancestors. Any other owner halts the run (`check contract`).
- `reason` (non-empty string): what is wrong; shown to the next pass.
- `check` (optional string): a stable name for the defect. `id` is accepted as an alias; `check` wins when both are present. Failure identity is `(owner, check)`, falling back to `(owner, reason)` when there is no `check`.
- Output that is empty, not JSON, not a non-empty list, or has malformed items becomes one `check-output` finding owned by the active step, with stdout/stderr snippets. A check that exceeds `--timeout` becomes a `timeout` finding.

### Blockers

When input is missing or a decision needs a human, the agent writes `blocked.json` at the repository root with non-empty `owner` and `reason` strings and a non-empty `evidence` list of strings. A valid blocker stops the run as `blocked`; remove the file and commit before `--resume`. An invalid blocker is reverted and reported as a `blocked` finding.

## `agents.json`

```json
{
  "agents": {
    "my-agent": {
      "command": ["my-agent-cli", "--cwd", "{workdir}", "-o", "{message_file}"],
      "cwd": "{workdir}"
    }
  },
  "default_agent": "my-agent"
}
```

Resolution order: `--agents PATH`, then `<repo>/agents.json`, then the bundled `ralph/agents.json`.

Each agent has a non-empty `command` list (executable first) and an optional `cwd` (default `{workdir}`). Placeholders: `{workdir}` (the repository root), `{prompt}` (prompt text as an argument), `{prompt_file}` (a temporary file holding the prompt), `{message_file}` (a temporary file the agent may write its final message to). When neither `{prompt}` nor `{prompt_file}` is used, the prompt is sent on stdin. The final message (from `{message_file}`, else stdout, else stderr) is kept for the record only. The agent's exit code does not decide anything.

## `.ralph/` layout

```
.ralph/state.json                 run state (written atomically after every pass)
.ralph/progress.md                one line per pass: time, agent, step, check exit, failure id, base commit
.ralph/runs/<run_id>/pass-NN.md   the agent's final message for each pass
```

## Development

```bash
python3 -B -m unittest discover -v   # tests
python3 -B ralph/check.py            # same suite via the gate command
python3 -O -B ralph/check.py         # again with assertions stripped
python3 -B dev/coverage.py           # stdlib line coverage; --save/--compare for baselines
```

Maintainer standards, module layout rules, and the testing/refactoring/review skills are in [AGENTS.md](AGENTS.md). Feature history is in [features/](features/README.md).

Modules (`workflow` is the base; `runner` is the top):

| Module | Responsibility |
| --- | --- |
| `ralph/workflow.py` | Load, validate, and resolve `workflow.json`; parameters and globs |
| `ralph/agents.py` | Load, validate, and render `agents.json` |
| `ralph/workspace.py` | Git operations, change detection, path enforcement, blockers |
| `ralph/checks.py` | Check execution, findings contract, failure ids |
| `ralph/state.py` | `.ralph/` paths, persistence, scheduling, validation, pass transitions |
| `ralph/runner.py` | `Runner` orchestration and the CLI |
