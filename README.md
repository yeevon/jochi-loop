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
| `--max-workers N` | Run up to N ready steps at once, each in its own isolated working copy (default 1: one step at a time in the main tree). See [Concurrent steps](#concurrent-steps). |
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
- `steps[].after` (optional): step IDs that must pass first. Omitting it everywhere gives a linear workflow in declared order. Steps run in topological order, ties broken by declaration order; one at a time by default, or concurrently with `--max-workers`. Cycles and unknown IDs are rejected.
- Globs are segment-aware: `*` stays within one path segment, `**` crosses directories.

### Enforcement after every pass

Edits outside the step's `writes` are reverted and reported as a `paths` finding; the pass fails. Any edit to a protected path reverts everything and halts the run (`checks modified`). The runner then makes exactly one commit per pass with the subject `ralph <run_id> <step> pass <n> <outcome>`.

### Retriggering

A downstream step's check may report findings owned by one of its ancestors. The runner marks that ancestor `needs_retry` with those findings, resets its descendants, and reruns it, so a reviewer step can send work back to the specialist at fault without rerunning unrelated siblings. The same failure repeating (same owner and check) stops the run as `repeated <id>`.

### Concurrent steps

With `--max-workers N` above 1, steps whose `after` dependencies have all passed run at the same time:

- **Disjoint `writes`.** Before pass 0 (and in `--dry-run`) every pair of steps where neither is an ancestor of the other must have `writes` globs that cannot match the same path; otherwise the run refuses to start and names both steps and globs. The check is conservative: two globs that differ only in a wildcard segment (for example `out/a_*.json` and `out/b_*.json`) count as overlapping. A root `blocked.json` is exempt. `--resume` may change `--max-workers`; the check runs again for the new value.
- **Isolation.** Every step runs in its own temporary `git worktree` of the current commit, outside the repository, and `{workdir}` in `agents.json` is that copy. An agent executable given under `{workdir}` must be tracked at `HEAD`, or it would be missing from the copy. Untracked and ignored files are not present in a copy.
- **Attribution.** After a session the runner compares the copy to its base commit (including anything the agent committed inside the copy, which is discarded). A change to a protected path halts the run (`checks modified`) naming the step, and nothing is copied back. A change outside the step's `writes` is a `paths` finding for that step and is never copied back. Only the step's own allowed files reach the main tree.
- **Edits to the main tree.** The main tree is clean when a batch starts and nothing is copied back until results are applied, so any change there during a batch (for example an agent writing through the repository's absolute path), and any new commit or branch switch there, cannot be attributed to one step. The runner reverts the edits, resets the run branch to the batch's base commit, commits every member as `discarded`, and stops the run `main tree modified`. An agent that writes into a sibling's working copy is misattributed to that sibling; fully containing agents needs sandboxing, not path checks.
- **Gitignored outputs.** A fresh working copy never contains ignored files, so with `--max-workers` above 1 a wildcard-free `writes` path that `.gitignore` ignores is refused before pass 0 (and in `--dry-run`), and ignored files left under a step's `writes` after its session are listed in a notice (`Not copied back ... (gitignored)`) but never copied back; the step's check decides whether an output is missing. This keeps build artifacts such as `__pycache__/` from stopping a run. Ignored files outside `writes` are discarded with the copy silently. A single-tree run still leaves ignored outputs in place and never commits them.
- **Checks and commits stay serial.** Each step's `check` runs in the main tree after its outputs are copied back. The runner waits for the whole batch, then applies results one at a time in topological order, writing one commit per pass, so state, progress, and git never race and results do not depend on which agent finished first. Each dispatched session is its own pass, and a batch never exceeds the remaining pass limit.
- **Outcomes that were not applied.** A member whose earlier sibling's check sent work back to a shared ancestor is committed with outcome `superseded` and its outputs are not copied back. After a halt (`checks modified`, `blocked`, `check contract`, `main tree modified`) the remaining members are committed as `discarded`. A `repeated` stop does not discard siblings. Otherwise the first stop reason wins, except that a halt replaces an earlier `repeated` stop (so a `blocked.json` written in the same batch is never resumed past). Both outcomes appear in `attempt_history`, and those steps run again on resume.
- **Cleanup.** Working copies are removed after every batch, including on failure, timeout, error, and interrupt. Copies orphaned by a killed runner are pruned at the next start; only `ralph-*` copies are ever unregistered, never your own worktrees. A kill between two members' commits loses only the uncommitted results: the saved state matches the last commit, and as after any killed run, discard the leftover uncommitted files before `--resume` (the dirty-tree refusal applies).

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
| `ralph/workspace.py` | Git operations, change detection, path enforcement, working copies, blockers |
| `ralph/checks.py` | Check execution, findings contract, failure ids |
| `ralph/state.py` | `.ralph/` paths, persistence, scheduling, validation, pass transitions |
| `ralph/runner.py` | `Runner` orchestration and the CLI |
