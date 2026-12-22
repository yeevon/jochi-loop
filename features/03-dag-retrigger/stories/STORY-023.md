# STORY-023 · Preview topological order and step dependencies in `--dry-run`

**Implemented** · Depends on: [STORY-019](STORY-019.md), [STORY-020](STORY-020.md) · [Feature 03](../FEATURE.md)

Update `Runner.dry_run()` so workflow authors can inspect the validated dependency graph, canonical topological execution order, and (on `--resume`) per-step status before invoking any agent.

## Acceptance criteria

- Render steps in `Runner.dry_run()` in canonical topological order (`workflow['order']`), respecting `after` dependencies even when `workflow.json` declares downstream steps earlier than their dependencies.
- Keep fresh `--dry-run` step headers unchanged (`Step N: <step_id>`) for compatibility with existing preview expectations.
- Print an `after` line for each step directly under the step header:
  - `  after: none` when the step has no dependencies
  - `  after: <dep1>, <dep2>` (in declared `after` order) when dependencies exist
- When `--dry-run --resume` is used on a resumable run, validate the saved DAG state and annotate each step header with its current status (for example, `Step 1: roster [passed]`, `Step 2: step_a [needs_retry]`).
- Preserve existing `--dry-run` output (run ID, branch, workflow ref, agent name & command template, pass limit, protected globs, parameters, `prompt`, `writes`, `check`) and guarantee zero agent calls and zero git or working-tree modifications.

## Review case

Stub tests run `--dry-run` on an out-of-order diamond workflow and on a paused/retriggered run with `--resume --dry-run`, verifying topological ordering, `after:` lines, fresh vs resume step header formats, and clean git/working-tree state.
