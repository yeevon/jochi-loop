# STORY-042 · Extract pure pass-outcome transitions into `ralph/state.py` and flatten `one_pass()`

**Implemented** · Phase C · Depends on: [STORY-039](STORY-039.md), [STORY-041](STORY-041.md) · [Feature 03.1](../FEATURE.md)

Move the riskiest logic — tainted-pass handling, clean pass, check-contract halt, self-only failure, and cross-step retrigger with repeated-failure detection — into pure functions, so `Runner.one_pass()` becomes a short, flat sequence.

## Acceptance criteria

- Add to `ralph/state.py` pure transition function(s) that take the state dict, resolved workflow, active step ID, guard findings, and check findings, mutate only the given state, and return `(outcome, log_failure, notice)`; `notice` carries the check-contract message that `Runner` prints via `self.out` (asserted by `tests/test_dag.py`).
- Cover the existing branches exactly: tainted pass (self findings only, never retrigger), clean pass (clear downstream `retrigger_failures` memory), invalid owners (`check contract` halt), self-only failure, cross-step retrigger (upstream reset, descendant reset including `BUG-007` behavior, repeated-fid detection for upstream and self).
- Remove the two `state['step_id'] = self.next_ready_step()` assignments inside the transition branches (overwritten unconditionally after `attempt_history` is appended); keep the single assignment after the transition.
- `Runner.one_pass()` reads as: pick step → invoke → enforce paths → inspect blocker → run check → transition → record attempt → log/save/commit, with no more than two levels of nesting.
- Extend `tests/test_state.py` with direct transition tests for every branch above, including `retrigger_failures` bookkeeping and stop-reason selection when both an upstream and a self fid repeat.

## Review case

Run the full suite normally and under `-O`, and `dev/coverage.py --compare dev/coverage-baseline.json`. Read `one_pass()` and the transition functions side by side with `main`'s `one_pass()` and confirm every assignment is accounted for.
