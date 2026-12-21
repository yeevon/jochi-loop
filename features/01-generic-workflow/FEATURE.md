# Feature 01 · Generic workflow runner

**Implemented** · Depends on: None · [Feature index](../README.md)

As a workflow author, I want `tools/ralph` to execute any workflow declared in a `workflow.json` file using external check commands, with zero Goblin Return story coupling.

## Context

The copied [ralph/runner.py](../../ralph/runner.py) has a solid core loop (fresh session per pass, path enforcement, repeated-failure stop, atomic state, per-pass commits, progress log), but it imports `evaluation.*`, `ralph.models`, and `ralph.iterations`, assumes `day`/`revision` paths, and embeds a stage-0 review plan freeze. This feature removes every Goblin Return dependency and turns those hard-coded behaviors into `workflow.json` configuration while keeping sequential execution.

## Scope

- **Workflow definition (`workflow.json`):**
  - `parameters`: list of named parameters passed on the CLI and substituted into paths, check commands, and prompts.
  - `protected`: glob patterns for files whose modification immediately halts the run (`checks modified`).
  - `steps`: ordered list of steps, each with `id`, `prompt` (path to plain markdown instructions), `writes` (writable path globs), and `check` (shell command).
- **External check contract:**
  - Runner executes each step's `check` command as a subprocess instead of importing Python check modules.
  - Exit code `0` means pass; non-zero fails the step and reads findings as JSON (`owner`, `check`/`id`, `reason`).
  - Runner never trusts an agent's self-reported success; only written files and the check command decide pass or retry.
- **Neutral prompts and templates:**
  - Step prompt contains everything the fresh session needs: task/skill markdown, resolved parameters, writable paths, check command, and previous findings.
  - Remove story-specific fields (`day`, `revision`, `preflight`, `.agents/skills/...` assumptions, `REVIEW_PROMPT.md` special-casing, and stage-0 plan-freeze hook).
- **Preserved core guards:**
  - Refuse a dirty working tree on start.
  - Revert writes outside the active step's `writes` and record a finding; halt the run if any `protected` file is modified.
  - Stop on repeated identical failure (`failure_id`), attempt/pass limit, or valid `blocked.json`.
  - Write `.ralph/state.json` atomically after every pass, append one line to `.ralph/progress.md`, save the agent's final message under `.ralph/runs/<run_id>/`, and commit each pass in the target repository.
  - Support `--dry-run` to preview resolved steps, writable paths, and check commands without invoking an agent or changing git state.
- **Standalone project hygiene:**
  - Keep `ralph` package and `tools/ralph` CLI naming.
  - Update [tests/test_runner.py](../../tests/test_runner.py) so the suite runs standalone with zero `evaluation` or Goblin Return imports.

## Out of scope

- Multi-agent command configuration and cross-agent resume (Feature 02).
- Dependency graphs (`after`) and cross-step retriggering (Feature 03).
- Concurrent step execution and isolated working copies (Feature 04).

## Exit criteria

- All standalone unit and stub-agent tests pass with zero Goblin Return dependencies.
- `tools/ralph` runs a real sequential 2-step sample workflow end to end (including a failing check retry and a clean pass) on a real agent before Feature 02 begins.

## Stories

| Story | Depends on |
| --- | --- |
| [STORY-001 · Remove Goblin Return imports and story-only files](stories/STORY-001.md) | None |
| [STORY-002 · Load and validate workflow.json](stories/STORY-002.md) | STORY-001 |
| [STORY-003 · Accept named CLI parameters and substitute placeholders](stories/STORY-003.md) | STORY-002 |
| [STORY-004 · Run external check commands and parse JSON findings](stories/STORY-004.md) | STORY-003 |
| [STORY-005 · Enforce protected and writable paths from workflow.json](stories/STORY-005.md) | STORY-003 |
| [STORY-006 · Render a neutral, self-contained step prompt](stories/STORY-006.md) | STORY-003 |
| [STORY-007 · Track generic run state, git history, and stop rules](stories/STORY-007.md) | STORY-004, STORY-005, STORY-006 |
| [STORY-008 · Preview a generic workflow with --dry-run](stories/STORY-008.md) | STORY-007 |
| [STORY-009 · Update CLI wrapper and standalone runner test suite](stories/STORY-009.md) | STORY-008 |
| [STORY-010 · Prove Feature 01 on a real 2-step workflow run](stories/STORY-010.md) | STORY-009 |

## Bugs

| Bug | Severity | Status |
| --- | --- | --- |
| [BUG-001 · Valid `blocked.json` stop reason overwritten by repeated `paths` finding](bugs/BUG-001.md) | Medium | Fixed |
| [BUG-002 · `--resume --limit N` runs an extra pass when `passes >= N`](bugs/BUG-002.md) | Low | Fixed |
| [BUG-003 · Invalid `blocked.json` is left behind and committed if the step passes](bugs/BUG-003.md) | Low | Fixed |
| [BUG-004 · `examples/two-step/workflow.json` hardcodes `examples/two-step/` path prefix](bugs/BUG-004.md) | Low | Fixed |
