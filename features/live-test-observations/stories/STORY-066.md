# STORY-066 · Command steps run a command instead of an agent

**Implemented** (c2af204) · Origin: [F-07](../F-07.md), [F-08](../F-08.md) · Decision: [D-12](../../../LESSONS.md#d-12--command-steps-run-a-command-instead-of-an-agent)

Setup before the first agent, and mechanical steps between stages, become steps of their own instead of side effects of checks.

## Acceptance criteria

- **Workflow:** a step has exactly one of `prompt` (an agent step) or `run` (a command step). `run` is a shell command with `{param}` placeholders like `check`. A command step needs no prompt file, and its `check` is optional; an agent step still requires one. `--dry-run` shows `run:` and `check: none`.
- **Execution:** the command runs as a check does: from the working tree's root (an isolated copy with `--max-workers` above 1), with `JOCHI_STEP` and `JOCHI_ANCESTORS`, in its own process group, bounded by `--check-timeout` (a `timeout` finding), and cancelled by a stop.
- **Result:** exit `0` with no path problems passes, after the optional `check`. A non-zero exit is judged by the findings contract: findings naming an ancestor send work back to it; self-owned findings (or a `check-output` finding) leave the step to retry, and a second identical failure stops as `repeated`. The `check` is skipped when the command failed.
- **Enforcement and record:** the step's `writes`, protected paths, and one commit per pass apply unchanged. Passes are recorded with agent `command` in `state.json` and `progress.md`; the pass message records the command and its exit code. A run of only command steps calls no agent.
- **Docs:** README (Command steps, step keys, placeholders), setup guide, `LESSONS.md` (D-12, fix approach).

## Tests

`tests/test_command_steps.py`:
- Workflow: exactly one of `prompt` or `run`; `check` optional only for command steps; undeclared placeholders in `run`; dry-run output.
- A setup step runs before the agents, is committed as its own pass with agent `command`, and its output is in the commit.
- A command between agent steps sends work back to the earlier step, which reruns with the finding.
- A command that fails on its own stops as `repeated` without calling later agents.
- Writes outside the command step's paths are reverted; an optional check runs after a clean command; a command past `--check-timeout` becomes a `timeout` finding; a run of only command steps calls no agent.
- With two workers, a command step runs in its own copy beside an agent step and the diamond completes.

Dropping a failed command's findings, or recording command passes under the agent's name, fails these tests.
