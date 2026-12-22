# STORY-049 · Dispatch ready steps concurrently and apply their results in order

**Implemented** · Depends on: [STORY-048](STORY-048.md) · [Feature 04](../FEATURE.md)

Run each batch from `ready_batch` concurrently, then apply results one at a time following the STORY-046 decisions.

## Acceptance criteria

- `Runner` dispatches the batch's sessions on a thread pool of at most `max_workers` threads (standard library `concurrent.futures`). Each worker only creates its copy, invokes the agent, and returns the final message and copy path; it never touches `self.state`, `.ralph/`, the main tree, or `self.out`.
- The main thread waits for the whole batch, then for each member in canonical order: enforces paths in its copy, copies back, inspects the blocker, runs the check, applies the result, writes the pass message and progress line, saves state, and commits. All copies are removed in a `finally` after the batch, including when a worker raises or a `KeyboardInterrupt` arrives while waiting.
- A member reset by an earlier member's result is committed empty as `superseded`; members after a `checks modified`, `blocked`, or `check contract` halt are committed empty as `discarded`; both are recorded in `attempt_history` with their pass numbers. A `repeated` stop does not discard siblings, and the first stop reason wins, except that a halt replaces an earlier `repeated` stop (BUG-010).
- When two members both write a valid `blocked.json`, the first in canonical order stops the run `blocked` and the rest are `discarded`.
- Batch size never exceeds `limit - passes`, so the pass limit is still exact.
- `README.md` and `skills/ralph-loop/SKILL.md` document `--max-workers`, the disjoint-`writes` rule, isolation, and the `superseded`/`discarded` outcomes. `dev/skills/review/SKILL.md` adds the new guards to its inventory (overlap refusal, per-copy protected halt, copy-back allowlist, copy cleanup, in-order result application).

## Review case

Stub-agent tests with the diamond example and `max_workers=2`: `step_a` and `step_b` provably overlap in time (each stub writes a start marker and waits, with a timeout, for the other's marker before finishing); a stray edit by `step_a` is attributed to `step_a` while `step_b` passes cleanly in the same batch; a protected edit by one member halts the run, discards its sibling, and leaves the main tree untouched; a member whose check blames `roster` makes its sibling `superseded`; finishing order is reversed (the later member finishes first) and the resulting state and commits are identical; the pass limit caps a batch. Every test audits that the commit count equals `state['passes']` and every subject starts with `ralph <run_id> `.
