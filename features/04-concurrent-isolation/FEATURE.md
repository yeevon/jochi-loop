# Feature 04 · Concurrent execution with isolated working copies

**Proposed** · Depends on: [Feature 03.1](../03.1-refactor-cleanup/FEATURE.md) · [Feature index](../README.md)

As a project owner, I want independent workflow steps whose dependencies have passed to run concurrently in isolated working copies so stray edits are attributable and never pollute the main working tree.

## Context

Running multiple agents concurrently in one shared working tree breaks path enforcement because the runner cannot tell which agent made a stray or protected edit. Per [story-pipeline-design.md](../../design/story-pipeline-design.md) (Option 2), each concurrent step runs in its own isolated working copy, and the runner copies only that step's declared outputs back into the main tree.

## Scope

- **Concurrent dispatch of ready steps:**
  - When multiple steps are ready simultaneously (all `after` dependencies passed), launch each in its own fresh agent session concurrently (with an optional `--max-workers` cap).
  - Validate before pass 0 that steps which can run concurrently do not have overlapping `writes` patterns.
- **Isolated working copies (Option 2):**
  - Create one isolated working copy per concurrent step (e.g., temporary git worktree checked out at the current commit) and pass that path as `{workdir}` to the agent command.
  - Inspect changed paths inside each step's isolated working copy independently after the session ends:
    - Any modification to a `protected` path halts the run (`checks modified`), attributes the offending step, and discards the copy.
    - Any modification outside the step's declared `writes` is attributed to that step, never copied back, and recorded as a `paths` finding for that step.
  - Copy only the step's declared `writes` files back into the main working tree once its path check passes.
- **Check, state, commit, and cleanup coordination:**
  - Run each step's `check` command deterministically against its outputs, serialize state updates, progress log entries, and git commits so git and `.ralph/state.json` never race.
  - Always clean up temporary working copies/worktrees on pass, failure, timeout, or runner error.
  - Resume works seamlessly if a run stops while some concurrent steps passed and others failed (passed steps stay passed; failed/unfinished steps re-run).

## Out of scope

- Distributed / multi-machine execution.
- Merging conflicting edits to the same output file from two concurrent steps (concurrent steps must own disjoint `writes`).

## Exit criteria

- Stub tests verify parallel execution of ready steps, accurate stray-edit attribution to the offending step while a clean sibling passes, protected-file halt without tainting the main tree, worktree cleanup on crash/timeout, and resume after partial batch failure, and assert every run-branch commit matches `ralph <run_id> ...`.
- Proven on a real run with two independent steps executing concurrently in separate working copies, passing checks, and committing cleanly into the main tree, with manual git-log audit confirming every commit on `ralph/<run_id>` starts with `ralph <run_id> `.

## Stories

| Story | Depends on |
| --- | --- |
| [STORY-046 · Define the batch model, add `--max-workers`, and validate disjoint `writes`](stories/STORY-046.md) | None |
| [STORY-047 · Add working-copy lifecycle and change detection to `ralph/workspace.py`](stories/STORY-047.md) | STORY-046 |
| [STORY-048 · Run each step in its own working copy with attributed path checks and copy-back](stories/STORY-048.md) | STORY-047 |
| [STORY-049 · Dispatch ready steps concurrently and apply their results in order](stories/STORY-049.md) | STORY-048 |
| [STORY-050 · Resume after partial batch failure, timeouts, and crashes during a batch](stories/STORY-050.md) | STORY-049 |
| [STORY-051 · Prove Feature 04 on a real concurrent diamond run](stories/STORY-051.md) | STORY-050 |

## Bugs

| Bug | Severity | Status |
| --- | --- | --- |
| [BUG-010 · A valid `blocked.json` behind an earlier `repeated` stop in the same batch is committed but never reported](bugs/BUG-010.md) | Medium | Fixed |
| [BUG-011 · `--dry-run` skips the tracked-executable check that a concurrent run enforces](bugs/BUG-011.md) | Low | Fixed |
| [BUG-012 · Orphaned working copies are not pruned when a killed concurrent run is resumed with `--max-workers 1`](bugs/BUG-012.md) | Low | Fixed |
| [BUG-013 · Agent edits to the main tree during a concurrent batch bypass path enforcement](bugs/BUG-013.md) | High | Fixed |
| [BUG-014 · Gitignored step outputs pass in single-tree mode but never leave an isolated working copy](bugs/BUG-014.md) | Medium | Fixed |
| [BUG-015 · Working-copy cleanup runs a repository-wide `git worktree prune`, dropping the user's own worktrees](bugs/BUG-015.md) | Medium | Fixed |
| [BUG-016 · A commit made straight to the main repository during a concurrent batch goes undetected](bugs/BUG-016.md) | Low | Fixed |
