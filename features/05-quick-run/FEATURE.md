# Feature 05 · Quick run with a task and a plain check command

**Proposed** · Depends on: [Feature 04](../04-concurrent-isolation/FEATURE.md) · [Feature index](../README.md)

As a new user, I want to point jochi-loop at my agent CLI, a task, and my existing test command, and have it run without writing `workflow.json`, prompt files, or check scripts, so I can try it in minutes and add a full workflow later only if I need one.

## Context

Today a first run needs a `workflow.json`, a prompt file, and a check script that prints the JSON findings contract. That is the biggest hurdle to adoption. An ordinary test command cannot be used as the check: a failing `pytest` or `npm test` prints no findings list, so it becomes a `check-output` finding whose identity is always `(owner, check-output)`, and the second failure in a row stops the run as `repeated`. So a plain check mode is a prerequisite for any zero-file run.

Choosing an agent is already one flag (`--agent NAME`, from the bundled `agents.json`). This feature assumes the user's LLM is an agent CLI they already have installed. Calling a model API directly is out of scope.

## Scope

- **Plain-text checks:**
  - A new optional step field, `check_format`: `findings` (default, today's contract) or `text`.
  - In `text` mode, exit 0 passes. Any other exit becomes one finding owned by the step, whose `reason` is the tail of the check's combined output (bounded length) and which has no `check` name. Failure identity is then `(owner, reason)`, so the run stops `repeated` only when the output is identical twice in a row; otherwise `--limit` caps the run.
  - Timeouts behave as today.
- **Quick run without workflow files:**
  - `tools/ralph --task "TEXT" --check "CMD"`, or `--task-file PATH` instead of `--task`, builds a one-step workflow in memory: one step, the task as its prompt, `writes` covering the whole repository except protected paths, and `check_format: text`.
  - Optional repeatable `--protect GLOB` adds protected paths. `.ralph/**` is always protected, and so is the task file when it lives in the repository.
  - The in-memory workflow is saved in `.ralph/state.json`, so `--resume` works without repeating the flags. Conflicting flags on resume are refused.
  - Refused when a `workflow.json` exists or `--workflow` is given, so there is never any doubt about which workflow runs.
  - `--dry-run` shows the generated workflow and warns when nothing beyond `.ralph/**` is protected, because the agent could otherwise edit the tests to make them pass.
- **Docs:** a "Quick run" section at the top of `README.md`, and the product skill updated where the prompt for a quick-run pass differs.

## Out of scope

- Settings files and agent defaults ([Feature 06](../06-settings-agent-defaults/FEATURE.md)).
- Generating workflow files ([Feature 07](../07-init-scaffold/FEATURE.md)).
- Calling model APIs or local models directly, without an agent CLI.
- Multi-step quick runs.

## Exit criteria

- Stub tests cover `text` checks (pass, failure finding, output tail, identity and `repeated` behavior, timeout), quick-run construction and refusals, resume without flags, the `--dry-run` warning, and the commit audit on every run.
- Proven on a real run: a disposable repository with a failing test command, run with `--task` and `--check` only, ends `complete` after the agent fixes the code, with `--protect` keeping the tests untouched, and a manual `git log` audit confirming every commit on `ralph/<run_id>` starts with `ralph <run_id> `.

## Stories

*To be broken down when this feature starts.*
