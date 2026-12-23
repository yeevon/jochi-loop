# jochi-loop

A generic, agent-agnostic workflow runner. You describe work as a DAG of steps in `workflow.json`; the runner starts one fresh agent session per pass, then decides whether to retry, advance, retrigger an upstream step, or stop based only on an **external check command**. The agent's own claim of success never counts.

The runner knows nothing about your domain. Its entire contract with a target repository is `workflow.json`, the agent configuration, and the check commands you write. Run state lives in the target repository under `.jochi/`, committed on a `jochi/<run_id>` branch; `jochi-loop` itself stores no runtime state.

**Origin.** jochi-loop started as an external Ralph loop: a fresh agent session per pass, with an external check deciding whether to continue. It adds a DAG of steps, retriggering of an upstream step from a downstream check, cross-agent resume, and concurrent steps in isolated working copies.

## Quick start

**Prerequisites:** git, Python 3 (standard library only; verified on 3.14), and an agent CLI on your `PATH`. The bundled agents and the default are listed under [`agents.json`](#agentsjson); `--dry-run` inside a repository with a `workflow.json` shows the agent a run will use.

### Try the example

```bash
mkdir /tmp/jochi-try && cp -r path/to/jochi-loop/examples/diamond/. /tmp/jochi-try/
cd /tmp/jochi-try && git init && git add -A && git commit -m 'Start from the diamond example'
path/to/jochi-loop/tools/jochi-loop --param topic=lantern --dry-run   # validate and preview
path/to/jochi-loop/tools/jochi-loop --param topic=lantern             # run (spends agent quota)
cat .jochi/progress.md                                                # one line per pass
```

`examples/diamond/` has one root step, two parallel specialists, and one reviewer that can send work back to either. `examples/two-step/` is a linear example that takes `--param item=...`.

### Set it up in your project

- By hand: write `workflow.json`, prompts, and check scripts as described in [`workflow.json`](#workflowjson) and [Check commands](#check-commands-and-the-findings-contract), commit them, then `tools/jochi-loop --dry-run` and run.
- With your agent: ask it to "set up jochi-loop in this project, following `skills/jochi-setup/SKILL.md`" from this checkout. It writes the files, runs `--dry-run` until clean, commits, and gives you the run command without starting a run.

To continue a stopped run: `tools/jochi-loop --resume`.

### Stopping a run

Stop a run with **Ctrl-C** in its terminal, by **closing that terminal**, or with **`tools/jochi-loop --stop`** from another terminal in the same repository. All three cancel the running pass: the agent session and the check are killed along with everything they started, the tree goes back to the last recorded pass (the pass is not counted and not committed), and the run ends as `stopped`. `tools/jochi-loop --resume` reruns the cancelled step. A new run stopped before its first pass leaves no branch behind.

These are the only supported ways to stop a run. Killing the runner any other way (`kill`, a task manager) can leave uncommitted files; see the last row of the table below. To keep a long run going after you close its window, start it inside `tmux` or `screen`.

## Stop reasons and what to do

The run prints `Stopped: <reason> · <run_id> · step <id> · loop <n> · <total> passes` and exits `1`, except `complete`, which exits `0`. The loop is the most passes any one step has had; the total counts every pass, agent sessions and command steps alike. A run stopped before any step ran shows `step none`.

The repository stays on the run branch so you can inspect the result and `--resume`. The last line says how to get back to where the run started, for example `On branch jochi/run-004. To return: git switch main`. Switch back before committing other work. A new run refuses to start on a `jochi/` branch, because it would build on the earlier run's files. The run's state is committed only on its run branch, so run `--resume` there (or on a branch made from it); elsewhere `--resume` names the run branches that can be resumed.

| Stop reason | Meaning | To continue |
| --- | --- | --- |
| `complete` | Every step passed its check. | Nothing. Merge or inspect branch `jochi/<run_id>`. |
| `limit` | A step that must run again has already had `--limit` passes; the run names it (`Step <id> reached the limit of N passes`). | `--resume --limit N` with a higher `N`. |
| `stopped` | Ctrl-C, a closed terminal, or `--stop` cancelled the running pass. | `--resume`. |
| `repeated <id>` | The same failure (owner and check, or owner and reason) came back twice in a row, or a step's pass failed with it 3 times since the step last passed (`Step <id> failed with <id> 3 times since it last passed`). The run names the findings and the step that reported them, and says when the step they were sent to changed no files on its last pass: a sign the two steps disagree. | Fix the cause (prompt, check, or output), commit it, then `--resume`. Failure memory resets. |
| `blocked` | An agent wrote a valid `blocked.json`. | Resolve what it names, remove `blocked.json`, commit, then `--resume`. |
| `checks modified` | An edit touched a protected path or `.jochi/**`; everything was reverted. | Fix the step so it does not need that path (or change `protected`), commit, then `--resume`. |
| `check contract` | A check named a step id that is neither the active step nor one of its ancestors (a sibling or downstream step), or an owner with whitespace inside it. | Fix the check script, commit, then `--resume`. |
| `main tree modified` | With `--max-workers` above 1, something changed the main tree during a batch. | Inspect, fix the cause, then `--resume`. |
| Leftover uncommitted files after a killed run | The runner was killed some other way than Ctrl-C, closing its terminal, or `--stop`. | Discard the leftovers (`git status`, `git restore`, `git clean`), then `--resume`. A dirty tree is refused. |

## CLI

`tools/jochi-loop [options]` (runs `python3 -m jochi.runner` with this repository on `PYTHONPATH`).

| Flag | Meaning |
| --- | --- |
| `--workflow PATH` | Workflow file (default `workflow.json`). |
| `--param KEY=VALUE` | Named parameter; repeatable. Must match the workflow's `parameters`. |
| `--agent NAME` | Agent from the agents config (default: its `default_agent`). |
| `--agents PATH` | Agents config file (see precedence below). |
| `--resume` | Resume the unfinished run saved in `.jochi/state.json`. |
| `--dry-run` | Validate everything and print the resolved plan; changes nothing. |
| `--run-checks` | With `--dry-run`: also run every step's check once on the current tree, undo its file changes, and report each result. A check that crashes (`check-output`), times out, or names an owner a real run would halt on counts as a problem; any problem makes the dry run exit `1`. Command steps' `run` commands are not executed. |
| `--limit N` | Maximum passes for each step (default 20, minimum 1). See [Pass limit](#pass-limit). |
| `--max-workers N` | Run up to N ready steps at once, each in its own isolated working copy (default 1: one step at a time in the main tree). See [Concurrent steps](#concurrent-steps). |
| `--timeout SECONDS` | Timeout for each agent session (default 3600). A timeout kills the session together with everything it started. |
| `--check-timeout SECONDS` | Timeout for each check run (default 600): the runner's own, and the agent's through `--run-check`, which gets the value from its session. A timed-out check is killed with everything it started and reported as a `timeout` finding. |
| `--stop` | Stop the run in this repository from another terminal; its running pass is cancelled. See [Stopping a run](#stopping-a-run). |
| `--run-check COMMAND` | For agents, not people: run a step's check command at the repository root, pass its output and exit code through, then undo every file it wrote. The pass prompt shows each check in this form. See [Check commands](#check-commands-and-the-findings-contract). |

Exit codes: `0` when the run completes; `1` when it stops for any other reason (limit, stop request, repeated failure, blocker, protected-path edit, check contract violation) or fails validation. `--dry-run` exits `0` when valid, and `1` when `--run-checks` finds a problem. Errors print `jochi-loop stopped: <reason>` to stderr.

### Pass limit

`--limit N` caps how many passes each step gets, retriggers and resumes included. The run's **loop** is the most passes any one step has had: step pass counts of 1, 1 and 2 mean the run is on loop 2. A review step that sends work back runs once per round, like the step it reviews, so a stage and its review count as one loop per round, not two; nothing needs to mark which steps are reviews.

The cost of a run is bounded by roughly `N` × the number of steps sessions, more than a single limit on all passes would allow. The `Stopped:` line and `progress.md` show both the loop and the total. Choose `N` for your run: with concurrency more sessions run per loop, so a lower limit keeps spending in check (for example `--limit 6` with `--max-workers 3`). The defaults are `--limit 20` and `--max-workers 1`.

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

- `parameters`: names you must supply with `--param`. `{name}` placeholders are substituted in `protected`, `writes`, `check`, `run`, and prompt files. Unknown placeholders in workflow fields are rejected before any pass runs. In prompt files, which may contain other braces, an unknown `{name}` is left as written, and `--dry-run` warns about each one.
- `computed` (optional): parameters the workflow works out instead of taking with `--param`, as `{"name": "shell command"}`, for example a file path looked up from another parameter. Each command runs once when a run starts, in the order given, from the repository root and bounded by `--check-timeout`; it may use parameters and earlier computed parameters, and its file changes are undone. It must exit `0` and print exactly one non-empty line, which becomes the value; anything else stops before the run starts. `--dry-run` shows the values. A resumed run keeps the values its start computed.
- `protected`: path globs the agent may never touch. `.jochi/**` is always protected.
- `write_groups` (optional): named lists of path globs that several steps may write, for example `{"stage": ["out/{topic}/trail.jsonl", "out/{topic}/*.md"]}`. A step lists `"@stage"` in its `writes` to include them. Every group must be used, and a group cannot include another.
- `steps[].id`: unique step name. `prompt`: instructions file (relative to the repository root). `writes`: the only paths this step may change (plus a root `blocked.json` and `upstream.json`). `check`: a shell command run from the repository root after every pass.
- `steps[].run` (instead of `prompt`): makes a [command step](#command-steps), which runs this shell command instead of an agent session. Its `check` is optional.
- `steps[].vars` (optional): values for this step only, as `{"name": "value"}`, used like parameters in its prompt file and its `prompt`, `run`, `writes`, `check`, and the write groups it includes. Several steps can then share one prompt file, for example review steps that differ only by `{"part": "2"}`. A value may use parameters and computed parameters (`"target": "out/{item}/part-2.json"`), but not other vars. A name cannot repeat a parameter's.
- `steps[].after` (optional): step IDs that must pass first. Omitting it everywhere gives a linear workflow in declared order. Steps run in topological order, ties broken by declaration order; one at a time by default, or concurrently with `--max-workers`. Cycles and unknown IDs are rejected.
- Globs are segment-aware: `*` stays within one path segment, `**` crosses directories.

### Command steps

A step with `run` instead of `prompt` runs that shell command and starts no agent session. Use one for setup the other steps need before the first agent starts (make it the first step, with the others `after` it), or for a mechanical step between stages, such as sealing a baseline, instead of hiding it in a check.

- The command runs like a check: from the repository root, with `JOCHI_STEP` and `JOCHI_ANCESTORS`, bounded by `--check-timeout`, stopped with the run. Exit `0` passes; a non-zero exit is judged by its stdout in the [findings format](#check-commands-and-the-findings-contract), so a command can send work back to an earlier step by naming it as the owner.
- Its file changes follow the same rules as an agent's: only `writes`, protected paths halt the run, and each pass is one commit. Write files, not empty folders: git does not keep empty folders, and isolated working copies would not have them.
- A `check`, when given, runs after a clean command. A command that fails on its own runs once more and then stops as `repeated`; fix the cause and `--resume`.
- Its passes count toward the per-step limit and are recorded with the agent name `command`. A run of only command steps needs no agent.

### Enforcement after every pass

Edits outside the step's `writes` are reverted and reported as a `paths` finding; the pass fails. Any edit to a protected path reverts everything and halts the run (`checks modified`). The runner then makes exactly one commit per pass with the subject `jochi <run_id> <step> pass <n> <outcome>`.

### Retriggering

A downstream step's check may report findings owned by one of its ancestors. The runner marks that ancestor `needs_retry` with those findings, resets its descendants, and reruns it, so a reviewer step can send work back to the specialist at fault without rerunning unrelated siblings. The same failure repeating (same owner and check) stops the run as `repeated <id>`: twice in a row, or 3 times for one step since that step last passed, which catches a review that cycles through the same few failures (A, B, A, B, A). A failure id names which owners and checks failed, not the specific problems, so a reviewer that keeps finding new problems under the same check name can also stop this way; the per-step limit bounds loops that do not repeat.

### Concurrent steps

With `--max-workers N` above 1, steps whose `after` dependencies have all passed run at the same time:

- **Disjoint `writes`.** Before pass 0 (and in `--dry-run`) every pair of steps where neither is an ancestor of the other must have `writes` globs that cannot match the same path; otherwise the run refuses to start and names both steps and globs. The check is conservative: two globs that differ only in a wildcard segment (for example `out/a_*.json` and `out/b_*.json`) count as overlapping. A root `blocked.json` is exempt. `--resume` may change `--max-workers`; the check runs again for the new value.
- **Isolation.** Every step runs in its own temporary `git worktree` of the current commit, outside the repository, and `{workdir}` in `agents.json` is that copy. An agent executable given under `{workdir}` must be tracked at `HEAD`, or it would be missing from the copy. Untracked and ignored files are not present in a copy.
- **Attribution.** After a session the runner compares the copy to its base commit (including anything the agent committed inside the copy, which is discarded). A change to a protected path halts the run (`checks modified`) naming the step, and nothing is copied back. A change outside the step's `writes` is a `paths` finding for that step and is never copied back. Only the step's own allowed files reach the main tree.
- **Edits to the main tree.** The main tree is clean when a batch starts and nothing is copied back until results are applied, so any change there during a batch (for example an agent writing through the repository's absolute path), and any new commit or branch switch there, cannot be attributed to one step. The runner reverts the edits, resets the run branch to the batch's base commit, commits every member as `discarded`, and stops the run `main tree modified`. An agent that writes into a sibling's working copy is misattributed to that sibling; fully containing agents needs sandboxing, not path checks.
- **Gitignored outputs.** A fresh working copy never contains ignored files, so with `--max-workers` above 1 a wildcard-free `writes` path that `.gitignore` ignores is refused before pass 0 (and in `--dry-run`), and ignored files left under a step's `writes` after its session are listed in a notice (`Not copied back ... (gitignored)`) but never copied back; the step's check decides whether an output is missing. This keeps build artifacts such as `__pycache__/` from stopping a run. Ignored files outside `writes` are discarded with the copy silently. A single-tree run still leaves ignored outputs in place and never commits them.
- **Checks and commits stay serial.** Each step's `check` runs in the main tree after its outputs are copied back. The runner waits for the whole batch, then applies results one at a time in topological order, writing one commit per pass, so state, progress, and git never race and results do not depend on which agent finished first. Each dispatched session is its own pass; a batch is bounded by `--max-workers`, and the pass limit applies per step.
- **Outcomes that were not applied.** A member whose earlier sibling's check sent work back to a shared ancestor is committed with outcome `superseded` and its outputs are not copied back. After a halt (`checks modified`, `blocked`, `check contract`, `main tree modified`) the remaining members are committed as `discarded`. A `repeated` stop does not discard siblings. Otherwise the first stop reason wins, except that a halt replaces an earlier `repeated` stop (so a `blocked.json` written in the same batch is never resumed past). Both outcomes appear in `attempt_history`, and those steps run again on resume.
- **Cleanup.** Working copies are removed after every batch, including on failure, timeout, error, and interrupt. Copies orphaned by a killed runner are pruned at the next start; only `jochi-*` copies are ever unregistered, never your own worktrees. A kill between two members' commits loses only the uncommitted results: the saved state matches the last commit, and as after any killed run, discard the leftover uncommitted files before `--resume` (the dirty-tree refusal applies).

## Check commands and the findings contract

The check command's **exit code is authoritative**: `0` passes the step, anything else fails it. On failure it must print a JSON list on stdout:

```json
[{"owner": "summary", "check": "length", "reason": "Summary is empty"}]
```

- `owner` (optional non-empty string): who must fix it. Leading and trailing whitespace is trimmed; whitespace inside an owner (`test a`) halts the run (`check contract`). An owner, and so a label, is a single token: a tool name with spaces must be joined (`source-coverage`). Names are case-sensitive and otherwise free: `test_a`, `test_A`, `test-a` and `test-A` are four different names. The runner assigns every finding by one fixed rule:
  - the active step's id, or one of its ancestors' ids: that step fixes it (an ancestor is retriggered);
  - any other step id (a sibling or downstream step): the run halts (`check contract`);
  - any other name, such as the tool or rule that reported it, or no `owner` at all: the active step fixes it, and the name is kept as the finding's label, shown to the next pass as `<step> (<name>)`.
- `reason` (non-empty string): what is wrong; shown to the next pass.
- `check` (optional string): a stable name for the defect. `id` is accepted as an alias; `check` wins when both are present. Failure identity is `(owner, check)`, falling back to `(owner, reason)` when there is no `check`; a label joins it, so two tools reporting the same `check` name stay distinct failures.
- Output that is empty, not JSON, not a non-empty list, or has malformed items becomes one `check-output` finding owned by the active step, with stdout/stderr snippets. A check that exceeds `--check-timeout` becomes a `timeout` finding; through `--run-check`, the agent sees the same finding, exit code 1, and the check's writes undone.

**Checks may write files** (receipts, baselines, reports). Only the runner's own check run counts: whatever it writes is committed with the pass, without a `writes` check. The agent's prompt shows the check as `tools/jochi-loop --run-check '<check>'`, which runs the check at the repository root, passes through its output and exit code, and then undoes every non-ignored file the check created, changed, or deleted, so the agent's own check runs never fail its pass. The undo writes files directly instead of through git, so it also works when an agent's sandbox makes `.git` read-only. If the undo itself fails, `--run-check` says so (`The check exited N, but undoing its file changes failed, ...`) instead of passing off the failure as the check's result.

Every check and every agent session runs with `JOCHI_STEP` (the active step id) and `JOCHI_ANCESTORS` (a JSON list of its ancestors' ids, in topological order) in its environment, so a check can route a finding upstream without hard-coding step ids, and it sees the same values whether the runner or the agent runs it. Step ids must not contain whitespace.

### Blockers

When input is missing or a decision needs a human, the agent writes `blocked.json` at the repository root with non-empty `owner` and `reason` strings and a non-empty `evidence` list of strings. A valid blocker stops the run as `blocked`; remove the file and commit before `--resume`. An invalid blocker is reverted and reported as a `blocked` finding.

### Sending work back

When a step cannot be done correctly because an earlier step's output is wrong, the agent writes `upstream.json` at the repository root: `owner` is one of the active step's ancestors (the prompt lists them), with non-empty `reason` and `evidence` like a blocker. The runner removes the file, so it is never committed, skips the step's check for that pass, and treats the report as a finding owned by that ancestor with check `upstream`: the ancestor reruns with the reason and evidence in its prompt, and the steps after it reset ([Retriggering](#retriggering)). Owners follow the same exact-name rules as check owners. The runner prints `Step <id> sent work back to <owner>: <reason>`.

- A report naming anything other than an ancestor, or a malformed file, is dropped and becomes an `upstream` finding on the active step, whose check then runs as usual.
- A `blocked.json` written in the same pass wins, and a pass that broke the path rules has its report ignored.
- Every report to the same ancestor has the same failure id, however it is worded, so a second report in a row from the same step stops the run as `repeated <id>`: the ancestor reran and the steps still disagree, which needs a person.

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

Resolution order: `--agents PATH`, then `<repo>/agents.json`, then the bundled `jochi/agents.json`.

The bundled agents are `codex`, `claude`, and `agy`; the default is `codex`. Some agent sandboxes make `.git` read-only; runs work with that (`--run-check` undoes a check's writes without writing to `.git`). The agent's executable is checked only when the workflow has an agent step.

Each agent has a non-empty `command` list (executable first) and an optional `cwd` (default `{workdir}`). Placeholders: `{workdir}` (the repository root, or the step's working copy when `--max-workers` is above 1), `{prompt}` (prompt text as an argument), `{prompt_file}` (a temporary file holding the prompt), `{message_file}` (a temporary file the agent may write its final message to). When neither `{prompt}` nor `{prompt_file}` is used, the prompt is sent on stdin. The final message (from `{message_file}`, else stdout, else stderr) is kept for the record only. The agent's exit code does not decide anything.

## `.jochi/` layout

```
.jochi/state.json                 run state (written atomically after every pass)
.jochi/progress.md                one line per pass: time, agent, step, pass, the step's attempt number, check exit, failure id, base commit
.jochi/runs/<run_id>/pass-NN.md   the agent's final message for each pass
```

## Development

```bash
python3 -B -m unittest discover -v   # tests
python3 -B jochi/check.py            # same suite via the gate command
python3 -O -B jochi/check.py         # again with assertions stripped
python3 -B dev/coverage.py           # stdlib line coverage; --save/--compare for baselines
```

Maintainer standards, module layout rules, and the testing/refactoring/review skills are in [AGENTS.md](AGENTS.md). Feature history is in [features/](features/README.md).

Modules (`workflow` is the base; `runner` is the top):

| Module | Responsibility |
| --- | --- |
| `jochi/workflow.py` | Load, validate, and resolve `workflow.json`; parameters and globs |
| `jochi/agents.py` | Load, validate, and render `agents.json` |
| `jochi/processes.py` | Process groups: timeouts, cancellation, and killing everything a command started |
| `jochi/workspace.py` | Git operations, change detection, path enforcement, working copies, blockers, upstream reports, the undo behind `--run-check` |
| `jochi/checks.py` | Check execution, findings contract, failure ids |
| `jochi/state.py` | `.jochi/` paths, persistence, scheduling, validation, pass transitions |
| `jochi/runner.py` | `Runner` orchestration and the CLI |
| `jochi/check.py` | The gate command: runs the test modules listed in `jochi/requirements.json` |
