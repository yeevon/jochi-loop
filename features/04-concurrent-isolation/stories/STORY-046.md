# STORY-046 · Define the batch model, add `--max-workers`, and validate disjoint `writes`

**Implemented** · Depends on: None · [Feature 04](../FEATURE.md)

Settle how concurrent work is counted, scheduled, and recorded before any agent runs concurrently, and refuse workflows whose concurrently-ready steps could write the same file. No execution behavior changes in this story.

## Decisions (binding for STORY-047 to STORY-051)

- **One pass per agent session, one commit per pass.** Every dispatched step session is a pass with its own number and its own `ralph <run_id> <step_id> pass <n> <outcome>` commit, so the existing audit (commit count equals `state['passes']`, every subject starts with `ralph <run_id> `) holds unchanged. A whole batch is never squashed into one commit.
- **Batch-synchronous scheduling.** The runner takes the ready steps in canonical topological order (`workflow['order']`), caps the batch at `min(max_workers, limit - passes)`, assigns pass numbers in that order at dispatch, waits for every session in the batch, then applies results one at a time in that same order. Completion order never affects state, so runs stay deterministic and reproducible.
- **Results applied in order can supersede later ones.** When applying an earlier result resets a later batch member (for example its check blames a shared ancestor, so that ancestor's descendants go back to `pending`), the later member's outputs are not copied back. Its pass is committed empty with outcome `superseded` and recorded in `attempt_history`; it does not touch `last_failure` or `retrigger_failures`.
- **Halts discard the rest of the batch.** If applying a result sets `checks modified`, `blocked`, or `check contract`, every remaining batch member is committed empty with outcome `discarded` and recorded in `attempt_history`, and the run stops with that first stop reason. A `repeated` stop does not discard siblings: their results are still applied (they are independent work), and the first stop reason set wins, except that a halt replaces an earlier `repeated` stop (BUG-010).
- **Checks run in the main tree.** A step's `check` runs in the main working tree after its outputs are copied back, exactly as today, so check scripts and finding semantics do not change.
- **Isolation only when `--max-workers` is greater than 1.** The default `--max-workers 1` keeps today's single-tree behavior byte for byte. With a value above 1, every step of the run (even a batch of one) runs in its own working copy so the agent's environment is the same for all steps in that run.
- **Progress log base.** Each progress line records the batch's base commit (the commit the step's working copy was created from), so lines within one batch share a base.

## Acceptance criteria

- `tools/ralph --max-workers N` (default `1`) and `Runner(max_workers=...)`; values below 1 raise `Stop` before pass 0. Until STORY-048 lands, `N > 1` on a real (non-dry) run raises `Stop('Concurrent execution is not available yet')`.
- `state.ready_batch(state, workflow, size)` returns up to `size` ready step IDs in canonical topological order; `size` of 1 equals `[next_ready_step()]`.
- `workflow.writes_may_overlap(a, b)` decides conservatively whether two resolved, segment-aware globs could match the same path:
  - neither has `**`: disjoint if segment counts differ, or if at some position both segments are wildcard-free and differ; otherwise overlapping.
  - either has `**`: disjoint only if their wildcard-free leading segments diverge before the first segment containing a wildcard; otherwise overlapping.
- When `max_workers > 1`, before pass 0 (and in `--dry-run`), every pair of steps where neither is an ancestor of the other is checked; any overlapping `writes` pair raises `Stop` naming both steps and both globs. `COMMON_WRITES` (`blocked.json`) is exempt.
- `--dry-run` prints `Max workers: N` and, when `N > 1`, the groups of steps that may run concurrently.
- With `--max-workers 1`, all existing tests pass unmodified.

## Review case

Unit tests in `tests/test_workflow.py` cover `writes_may_overlap` (literal vs literal, `*` same/different tails, differing segment counts, `**` with diverging and shared prefixes, params already substituted). `tests/test_dag.py` covers `ready_batch` ordering and caps. A runner test shows the overlap `Stop` on a diamond whose `step_a` and `step_b` share `out/{topic}/*.json`, and that the same workflow is accepted at `--max-workers 1`.
