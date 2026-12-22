# STORY-020 · Replace linear step index with per-step DAG state and ready-step scheduler

**Implemented** · Depends on: [STORY-019](STORY-019.md) · [Feature 03](../FEATURE.md)

Replace the single linear `step_index` and top-level `findings`/`failure` state fields in `ralph/runner.py` with per-step DAG state in `.ralph/state.json`, select runnable steps deterministically from the dependency graph, and keep the existing test suite green on the new schema.

## Acceptance criteria

- Replace `step_index`, top-level `findings`, and top-level `failure` in `.ralph/state.json` with a `steps` mapping keyed by `step_id` (ordered by `workflow['order']`), where each step entry stores:
  - `status`: `'pending'` | `'passed'` | `'needs_retry'`
  - `findings`: list of active self-check findings owned by that step (`[]` initially)
  - `retrigger_findings`: list of active upstream-routed findings received from downstream steps (`[]` initially)
  - `attempt_history`: list of pass attempt records for that step (`{"pass": int, "agent": str, "exit_code": int, "outcome": str}`)
  - `last_failure`: last self-check `failure_id` string or `None`
  - `retrigger_failures`: mapping of `{source_step_id: failure_id}` (`{}` initially)
- Keep top-level state keys `run_id`, `workflow`, `params`, `agent`, `branch`, `step_id` (the next ready step ID, or `None` when all steps are `passed`), `passes`, `stop_reason`, and `finished`.
- Implement ready-step discovery helpers:
  - `ready_steps()` returns all step IDs in `workflow['order']` whose `status != 'passed'` and whose `after` dependencies all have `status == 'passed'` (enabling Feature 04 concurrent batch dispatch without scheduler rework).
  - `next_ready_step()` returns `ready_steps()[0]` when non-empty, else `None`.
  - When `next_ready_step()` is `None` (all steps `passed`), set `stop_reason = 'complete'`, `step_id = None`, and `finished = True`.
- Append one attempt record to `state['steps'][step_id]['attempt_history']` on every pass (pass, failure, blocked, or halted).
- Validate `.ralph/state.json` on `--resume`: raise `Stop` if `steps` is missing, malformed, has invalid field types/statuses, does not match the resolved workflow's step IDs, or violates graph consistency (e.g., a `passed` step with any non-`passed` dependency in `after`).
- Update existing `tests/test_runner.py` state assertions to the per-step `steps` schema so `python3 -B ralph/check.py` stays green immediately on this story's commit.

## Review case

Run `python3 -B ralph/check.py` confirming all existing tests pass on the per-step schema, and verify via stub tests that a reverse-declared 1 -> 2 -> 1 diamond workflow runs in topological order, persists per-step state/attempt history, and rejects corrupted or graph-inconsistent `steps` state on `--resume`.
