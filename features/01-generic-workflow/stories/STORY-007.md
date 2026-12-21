# STORY-007 · Track generic run state, git history, and stop rules

**Implemented** · Depends on: [STORY-004](STORY-004.md), [STORY-005](STORY-005.md), [STORY-006](STORY-006.md) · [Feature 01](../FEATURE.md)

Replace Goblin Return's `day`/`revision`/`stage` tracking with generic run state, git branch/commit naming, progress logging, resume, and stop rules.

## Acceptance criteria

- Refuse to start a new run when the target repository's git working tree has uncommitted changes.
- Store all runner state and logs inside the target repository under `.ralph/` (`jochi-loop` itself stores no runtime state).
- Generate a unique `run_id` (for example `run-001`, `run-002` based on `.ralph/runs/`) and create branch `ralph/<run_id>` in the target repository on a fresh run.
- Persist `.ralph/state.json` atomically after every pass with: `run_id`, `workflow`, `params`, `branch`, `step_index`, `step_id`, `passes`, `findings`, `failure`, `stop_reason`, and `finished`.
- Advance `step_index` sequentially when a step passes; mark `stop_reason = "complete"` and `finished = True` after the last step passes.
- Preserve existing stop rules without Goblin Return or `ralph/requirements.json` dependencies:
  - repeated identical `failure_id` twice in a row stops with `repeated <id>`
  - reaching `--limit` (default constant `20`, never reading `ralph/requirements.json`) stops with `limit`
  - a valid `blocked.json` at the target repository root (with non-empty string `owner`, non-empty string `reason`, and non-empty `evidence` list) stops with `blocked`
- Save each pass's final message under `.ralph/runs/<run_id>/pass-NN.md`, append one line to `.ralph/progress.md`, and commit every pass in the target repository with a generic subject (`ralph <run_id> <step_id> pass <N> <outcome>`).
- `--resume` switches to the unfinished run's branch, restores `workflow` and `params` from `.ralph/state.json`, and continues from the current step; starting without `--resume` when an unfinished run exists raises `Stop`.

## Review case

Stub tests verify dirty-tree refusal, atomic state updates, branch and commit naming, progress log alignment with git commits, repeated-failure stop, pass-limit stop, `blocked.json` stop, and `--resume` continuation.
