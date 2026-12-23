# STORY-064 · A failure that returns 3 times since the step last passed is a repeat

**Implemented** (c7e7806) · Origin: [F-09](../F-09.md) · Decision: [D-10](../../../LESSONS.md#d-10--a-failure-that-returns-3-times-since-the-step-last-passed-is-a-repeat)

A review that cycles through the same few failures stops as `repeated` instead of running to the limit.

## Acceptance criteria

- **Count:** each step keeps `failure_counts` in `state.json`, the number of its passes that failed with each failure id since it last passed. Every failed pass that was checked counts, including path and timeout failures; halts do not.
- **Stop:** when a count reaches 3 (`REPEAT_LIMIT`), the run stops as `repeated <id>` and prints `Step <id> failed with <id> <n> times since it last passed` before the `Stopped:` line. The back-to-back rules are unchanged.
- **Reset:** the step's clean pass clears its counts. Being reset by an upstream retrigger does not. Resuming after a `repeated` stop clears every step's counts, as it clears the back-to-back memory.
- **Old runs:** a state saved without `failure_counts` resumes with empty counts. A malformed value is refused on resume.
- **Docs:** README (stop reasons, retriggering), setup-guide stop table, `LESSONS.md` (D-10, fix approach).

## Tests

- `tests/test_runner.py` `RecurringFailureTests`: a review cycling A, B, A, B, A stops at pass 10 naming the review step, and resume completes; failures that keep changing run to the limit; a step that passes between failures never reaches the count; a state saved without counts resumes. Removing the stop, the reset on pass, or the reset on resume fails these tests.
- `tests/test_guards.py`: malformed `failure_counts` values are refused.
- `tests/test_state.py`: the new step state includes `failure_counts`.

## Not in scope

Item-level failure identity ([WATCH-004](../../backlog/WATCH-004.md)). A reviewer that finds new problems under the same check names can now stop as `repeated` after 3 rounds; if real runs show that, WATCH-004 is the fix.
