# Feature 03 · DAG scheduling and cross-step retriggering

**Implemented** · Depends on: [Feature 02](../02-agent-agnostic/FEATURE.md) · [Feature index](../README.md)

As a workflow author, I want steps to declare dependencies with `after` and allow a downstream check or reviewer to retrigger only the specific upstream step that owns a finding.

## Context

In the redesigned story extractor, specialists depend on `roster` and a `reviewer` runs after the specialists. A linear stage counter (`0, 1, 2...`) forces unrelated steps into lockstep and cannot re-run a single failed specialist without re-running its passing siblings.

## Scope

- **Dependency graph (`after`):**
  - Steps declare upstream dependencies via `after: ["step_a", ...]`.
  - Validate the workflow graph before pass 0: reject unknown step IDs in `after`, duplicate step IDs, and cycles.
  - Replace the single integer `stage` state field with per-step state (`pending`, `passed`, `needs_retry`, findings, attempt history, last failure ID).
  - A step is ready when it is not `passed` and all steps in its `after` list are `passed`.
- **Cross-step finding ownership and retriggering:**
  - A check command (or a reviewer step's check) may return findings whose `owner` is a different upstream step ID.
  - Validate that every finding's `owner` resolves to a known step (or report an explicit check-contract error).
  - When upstream step `X` receives findings from downstream step `Y`:
    - Mark `X` as needing retry with only the findings owned by `X`.
    - Mark downstream dependents of `X` (such as `Y`) as needing re-verification once `X` passes again.
    - Leave unaffected sibling steps marked `passed` so they are never rerun.
- **Per-step retry and stop rules:**
  - Repeated-failure detection (`failure_id`) and attempt tracking work per step while respecting the global run pass limit.
  - A retriggered step receives only its own active findings in its prompt.
- **Dry-run preview:**
  - `--dry-run` displays step dependencies (`after`) in topological order.

## Out of scope

- Running ready steps at the same time in parallel (Feature 04). (In this feature, ready steps still run one at a time in deterministic order so DAG and retrigger semantics are proven cleanly first.)

## Exit criteria

- Stub tests verify cycle/missing-dep rejection, topological scheduling, cross-step finding routing, selective specialist retriggering without rerunning unaffected siblings, and per-step repeated-failure stops, and assert every run-branch commit matches `ralph <run_id> ...`.
- Proven on a real run with a 1 -> 2 -> 1 diamond workflow (e.g., `roster` -> `step_a`, `step_b` -> `reviewer`) where a reviewer finding owned by `step_a` retriggers only `step_a` and `reviewer`, never `step_b`, with manual git-log audit confirming every commit on `ralph/<run_id>` starts with `ralph <run_id> `.

## Stories

| Story | Depends on |
| --- | --- |
| [STORY-019 · Validate step `after` dependency graph and compute topological order](stories/STORY-019.md) | None |
| [STORY-020 · Replace linear step index with per-step DAG state and ready-step scheduler](stories/STORY-020.md) | STORY-019 |
| [STORY-021 · Validate finding owners and route cross-step retriggering](stories/STORY-021.md) | STORY-020 |
| [STORY-022 · Enforce per-step repeated-failure rules, scoped prompts, and DAG-aware resume](stories/STORY-022.md) | STORY-021 |
| [STORY-023 · Preview topological order and step dependencies in `--dry-run`](stories/STORY-023.md) | STORY-019, STORY-020 |
| [STORY-024 · Add diamond workflow example and declare `after` in two-step example](stories/STORY-024.md) | STORY-023 |
| [STORY-025 · Add standalone unit and stub-agent tests for DAG scheduling and retriggering](stories/STORY-025.md) | STORY-022, STORY-023, STORY-024 |
| [STORY-026 · Prove Feature 03 on a real diamond workflow run with selective retriggering](stories/STORY-026.md) | STORY-025 |

## Bugs

| Bug | Severity | Status |
| --- | --- | --- |
| [BUG-007 · Resetting downstream dependents does not clear `retrigger_failures` in multi-tier DAGs](bugs/BUG-007.md) | Medium | Fixed |
| [BUG-008 · `examples/diamond/checks/check_part.py` crashes on malformed or non-object `roster.json`](bugs/BUG-008.md) | Low | Fixed |
| [BUG-009 · `Harness.run()` commit audit in `test_runner.py` is fragile on branch switches and `check contract` resume is untested](bugs/BUG-009.md) | Low | Fixed |
